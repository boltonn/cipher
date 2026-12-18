"""Selector extraction workflow (SELECTOR_EXTRACTION enrichment).

Two passes per file, both writing `mention` rows that are already resolved to a
`selector` entity (selectors resolve `by_value`, so no sweep is needed):

  * **email headers** (`EmailMetadata` on the `ExtractedText` row) -- every
    `from` / `sender` / `to` / `cc` / `bcc` participant becomes an `email`
    selector + a `structured_field` mention with `field_path` = `header.from` /
    `header.to[1]` / ..., plus an *unresolved* untyped name mention for any
    display name (for the Review queue).

  * **free text** (`ExtractedText.content`) -- `pyselectors.extract_selectors`
    over the body: phone / email / ip / iban / imei / crypto / social-handle
    spans with real char offsets into `content`, kind attributes, and a
    context-scored confidence. Uses `DocumentMetadata.detected_language` as the
    language hint.

Re-runnable: `queue_enrichments_by_filter` only queues files without a
SELECTOR_EXTRACTION row, and a completed row is never revisited, so a second
run is a no-op until `reset-entities` clears them (or `--rescan` requeues them).
A file whose header mentions exist keeps them; the body pass is additive -- it
only writes spans the earlier run didn't, so a rescan fills gaps without
duplicating (or discarding Review decisions).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresEntityRepository,
    PostgresExtractedTextRepository,
    PostgresLocationRepository,
    PostgresMentionRepository,
)
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.content_keys import texts_done
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.email import (
    RELAYED_SUFFIX,
    EmailAddress,
    EmailMetadata,
    display_name_without_address,
    split_relayed_name,
)
from cipher.schemas.content.extraction import ExtractedText
from cipher.schemas.content.text_correction import correction_filter
from cipher.schemas.graph.location import LocationCreate
from cipher.schemas.graph.mention import MentionCreate, MentionedType
from cipher.schemas.graph.ontology import EntityType, LocationSource, SelectorType
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    EnrichableType,
    EnrichmentBatchItem,
    EnrichmentType,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_HEADER_EXTRACTOR = "email_headers"
_TEXT_EXTRACTOR = "selectors"
_TEXT_CONTEXT_WINDOW = 80


def _email_participants(metadata: EmailMetadata) -> list[tuple[str, EmailAddress]]:
    """Pair every header participant with its dotted `field_path`."""
    pairs: list[tuple[str, EmailAddress]] = []
    if metadata.sent_from is not None:
        pairs.append(("header.from", metadata.sent_from))
    if metadata.sender is not None:
        pairs.append(("header.sender", metadata.sender))
    for index, participant in enumerate(metadata.sent_to):
        pairs.append((f"header.to[{index}]", participant))
    for index, participant in enumerate(metadata.cc):
        pairs.append((f"header.cc[{index}]", participant))
    for index, participant in enumerate(metadata.bcc):
        pairs.append((f"header.bcc[{index}]", participant))
    return pairs


async def _resolve_selector(
    cache: dict[tuple, str],
    entity_repo: PostgresEntityRepository,
    *,
    dataset_id: str,
    selector_type: SelectorType,
    normalized_value: str,
    raw_value: str,
    selector_subtype=None,
    region_hint: str | None = None,
    attributes: dict[str, str] | None = None,
) -> str:
    """Resolve a selector via a per-run cache.

    A value recurring across thousands of files (quoted reply chains) is looked
    up once, not once per file. A new selector joins the batch's one commit instead of committing on its own.
    """
    key = (dataset_id, selector_type, normalized_value)
    hit = cache.get(key)
    if hit is not None:
        return hit
    entity, _ = await entity_repo.get_or_create_selector(
        dataset_id=dataset_id,
        selector_type=selector_type,
        selector_subtype=selector_subtype,
        raw_value=raw_value,
        normalized_value=normalized_value,
        region_hint=region_hint,
        display_name=normalized_value,
        attributes=attributes,
        commit=False,
    )
    cache[key] = entity.id
    return entity.id


@dataclass
class _Repos:
    """The repositories one run uses, all on its session."""

    session: "AsyncSession"
    texts: PostgresExtractedTextRepository
    entities: PostgresEntityRepository
    mentions: PostgresMentionRepository
    locations: PostgresLocationRepository
    enrichments: PostgresEnrichmentRepository

    @classmethod
    def on(cls, session: "AsyncSession") -> "_Repos":
        return cls(
            session=session,
            texts=PostgresExtractedTextRepository(session=session),
            entities=PostgresEntityRepository(session=session),
            mentions=PostgresMentionRepository(session=session),
            locations=PostgresLocationRepository(session=session),
            enrichments=PostgresEnrichmentRepository(session=session),
        )


async def _file_mentions(
    file_resource: dict,
    *,
    extracted: ExtractedText,
    repos: _Repos,
    has_header_mentions: bool,
    existing_offsets: set[tuple[str | None, int]],
    selector_cache: dict[tuple, str],
    processed: set[str],
) -> list[MentionCreate]:
    """Both selector passes over one file: the mentions to write (the copy's map points are written here).

    The header pass is per copy (its own headers); the body pass runs once per text (`processed`: texts a copy
    already did), apart from the copy's map points, which belong to the copy's dataset.
    """
    file_id = file_resource["id"]
    dataset_id = file_resource["dataset_id"]
    mentions: list[MentionCreate] = []
    if isinstance(extracted.metadata, EmailMetadata) and not has_header_mentions:
        mentions += await _extract_email_selectors(
            dataset_id=dataset_id,
            file_id=file_id,
            extracted=extracted,
            entity_repo=repos.entities,
            selector_cache=selector_cache,
        )
    if extracted.id in processed:
        await _extract_text_coordinates(
            dataset_id=dataset_id,
            file_id=file_id,
            extracted=extracted,
            location_repo=repos.locations,
            write_mentions=False,
        )
        return mentions
    processed.add(extracted.id)
    keep = (
        correction_filter(
            corrected_ranges=extracted.corrected_ranges or [],
            taken=await repos.mentions.text_spans(mentioned_id=extracted.id),
        )
        if extracted.is_content_corrected
        else None
    )
    mentions += await _extract_text_selectors(
        dataset_id=dataset_id,
        extracted=extracted,
        entity_repo=repos.entities,
        selector_cache=selector_cache,
        skip_offsets=existing_offsets,
        keep=keep,
    )
    mentions += await _extract_text_coordinates(
        dataset_id=dataset_id,
        file_id=file_id,
        extracted=extracted,
        location_repo=repos.locations,
        keep=keep,
        write_mentions=not existing_offsets or keep is not None,
    )
    return mentions


async def _extract_batch(
    items: list[EnrichmentBatchItem],
    *,
    repos: _Repos,
    selector_cache: dict[tuple, str],
    processed: set[str],
) -> tuple[int, int, int]:
    """Extract and record one batch in one commit: one read of each kind, one mention insert.

    Returns `(completed, failed, mentions written)`. A file whose passes raise fails alone; a database
    error propagates, for the caller to roll the batch back.
    """
    texts = await repos.texts.get_by_file_ids([item.resource["id"] for item in items])
    has_header_mentions = await repos.mentions.with_extractor_mentions(
        mentioned_type=MentionedType.STRUCTURED_FIELD,
        mentioned_ids=[file_id for file_id, text in texts.items() if isinstance(text.metadata, EmailMetadata)],
        extractor=_HEADER_EXTRACTOR,
    )
    existing_offsets = await repos.mentions.extractor_offsets(
        mentioned_type=MentionedType.EXTRACTED_TEXT,
        mentioned_ids=sorted({text.id for text in texts.values()} - processed),
        extractor=_TEXT_EXTRACTOR,
    )
    mentions: list[MentionCreate] = []
    completed: list[str] = []
    failed: dict[str, str | BaseException] = {}
    for item in items:
        file_id = item.resource["id"]
        try:
            if (extracted := texts.get(file_id)) is not None:
                mentions += await _file_mentions(
                    item.resource,
                    extracted=extracted,
                    repos=repos,
                    has_header_mentions=file_id in has_header_mentions,
                    existing_offsets=existing_offsets.get(extracted.id, set()),
                    selector_cache=selector_cache,
                    processed=processed,
                )
            completed.append(item.enrichment.id)
        except SQLAlchemyError:
            raise
        except Exception as e:
            logger.error(f"Selector extraction failed for file {file_id}: {e}")
            failed[item.enrichment.id] = e
    written = await repos.mentions.add_mentions_batch(mentions, commit=False)
    if completed:
        await repos.enrichments.mark_completed_batch(completed)
    await repos.enrichments.mark_failed(failed)
    await repos.session.commit()
    return len(completed), len(failed), written


async def _extract_or_split(
    items: list[EnrichmentBatchItem],
    *,
    repos: _Repos,
    selector_cache: dict[tuple, str],
    processed: set[str],
) -> tuple[int, int, int]:
    """`_extract_batch`, redone file by file after a database error so one bad file fails alone."""
    before = set(processed)
    try:
        return await _extract_batch(items, repos=repos, selector_cache=selector_cache, processed=processed)
    except SQLAlchemyError as e:
        await repos.session.rollback()
        selector_cache.clear()  # the rollback dropped uncommitted selectors the cache points at
        processed.intersection_update(before)
        if len(items) == 1:
            logger.error(f"Selector extraction failed for file {items[0].resource['id']}: {e}")
            await repos.enrichments.mark_failed({items[0].enrichment.id: e})
            await repos.session.commit()
            return 0, 1, 0
        totals = [
            await _extract_or_split([item], repos=repos, selector_cache=selector_cache, processed=processed)
            for item in items
        ]
        return sum(t[0] for t in totals), sum(t[1] for t in totals), sum(t[2] for t in totals)


async def _extract_email_selectors(
    *,
    dataset_id: str,
    file_id: str,
    extracted,
    entity_repo: PostgresEntityRepository,
    selector_cache: dict[tuple, str],
) -> list[MentionCreate]:
    """Turn one email's header participants into selector entities + copy-level mentions (`mentioned_id` = the file)."""
    from pyselectors.normalize import normalize_email

    mentions: list[MentionCreate] = []
    seen: set[tuple[str, str]] = set()

    for field_path, participant in _email_participants(extracted.metadata):
        normalized = normalize_email(participant.value)
        if not normalized or "@" not in normalized:
            continue
        if (field_path, normalized) in seen:
            continue
        seen.add((field_path, normalized))

        selector_entity_id = await _resolve_selector(
            selector_cache,
            entity_repo,
            dataset_id=dataset_id,
            selector_type=SelectorType.EMAIL,
            normalized_value=normalized,
            raw_value=participant.value,
        )

        mentions.append(
            MentionCreate(
                dataset_ids=[dataset_id],
                entity_id=selector_entity_id,
                mentioned_type=MentionedType.STRUCTURED_FIELD,
                mentioned_id=file_id,
                file_id=file_id,
                surface_text=f"{participant.name.strip()} <{participant.value}>"
                if participant.name and participant.name.strip()
                else participant.value,
                entity_type=EntityType.SELECTOR,
                entity_attribute="value",
                selector_type=SelectorType.EMAIL,
                normalized_value=normalized,
                field_path=field_path,
                context=participant.name.strip() if participant.name else None,
                extractor=_HEADER_EXTRACTOR,
                extraction_confidence=1.0,
            )
        )

        if name := (participant.name or "").strip():
            # A display name on an address is an actor name of unknown kind --
            # "Greg Wexley" and "Medium Daily Digest" are indistinguishable here.
            # Leave entity_type null so it lands in Review as an untyped name for
            # an analyst (or a later NER pass) to call person vs organization,
            # rather than silently minting a wrong `person`.
            # A relayed sender ("Jamie Keller via Tidewater Sports") names the poster, but the
            # address is the service's: keep the poster's name, drop the address.
            # Its own field path keeps it from pairing with the address (pairing is by field path).
            address: str | None = participant.value
            name_field_path = field_path
            if relayed := split_relayed_name(name, address=participant.value):
                name, address, name_field_path = relayed[0], None, f"{field_path}{RELAYED_SUFFIX}"
            # An address is a selector, never a name: `Ann Lee (ann@firm.com)` keeps `Ann Lee`, a bare
            # address (or `news@site.com via SurveyMonkey`) leaves no name at all.
            if not (name := display_name_without_address(name)):
                continue
            mentions.append(
                MentionCreate(
                    dataset_ids=[dataset_id],
                    entity_id=None,
                    mentioned_type=MentionedType.STRUCTURED_FIELD,
                    mentioned_id=file_id,
                    file_id=file_id,
                    surface_text=name,
                    entity_type=None,
                    entity_attribute="name",
                    normalized_value=normalize_name(name),
                    field_path=name_field_path,
                    context=address,
                    extractor=_HEADER_EXTRACTOR,
                    extraction_confidence=1.0,
                )
            )

    return mentions


def _context_snippet(content: str, start: int, end: int) -> str:
    """A newline-collapsed window around a span, mirroring extract_entities."""
    lo = max(0, start - _TEXT_CONTEXT_WINDOW)
    hi = min(len(content), end + _TEXT_CONTEXT_WINDOW)
    return content[lo:hi].replace("\n", " ").strip()


def _span_to_mention(
    span, *, dataset_ids: list[str], extracted_id: str, content: str, entity_id: str | None = None
) -> MentionCreate:
    """Map one `SelectorSpan` to a resolved selector mention in a text (pure; no DB)."""
    return MentionCreate(
        dataset_ids=dataset_ids,
        entity_id=entity_id,
        mentioned_type=MentionedType.EXTRACTED_TEXT,
        mentioned_id=extracted_id,
        surface_text=span.raw_value,
        entity_type=EntityType.SELECTOR,
        entity_attribute="value",
        selector_type=span.selector_type,
        selector_subtype=span.selector_subtype,
        normalized_value=span.normalized_value,
        start_offset=span.start_offset,
        end_offset=span.end_offset,
        context=_context_snippet(content, span.start_offset, span.end_offset),
        extractor=_TEXT_EXTRACTOR,
        extraction_confidence=span.confidence,
    )


async def _extract_text_selectors(
    *,
    dataset_id: str,
    extracted,
    entity_repo: PostgresEntityRepository,
    selector_cache: dict[tuple, str],
    types: set[SelectorType] | None = None,
    skip_offsets: set[tuple[str | None, int]] | None = None,
    keep: Callable[[int, int], bool] | None = None,
) -> list[MentionCreate]:
    """Run `pyselectors.extract_selectors` over `ExtractedText.content` (only ``types``, when given).

    Spans whose ``(selector_type, start_offset)`` is in ``skip_offsets`` (already written
    by an earlier run) are skipped, so a re-scan only adds what that run missed; so are
    spans ``keep`` rejects (a corrected text: `correction_filter`).

    Offsets are char positions into `content`, the same contract NER uses.
    `DocumentMetadata.detected_language` seeds the context lexicon and phone
    region. Selector mentions are written already resolved (selectors resolve
    `by_value`), tagged `extractor="selectors"` -> `MentionProvenance.PATTERN`.
    """
    import asyncio

    from pyselectors import extract_selectors

    content = extracted.content or ""
    if not content.strip():
        return []

    language = extracted.metadata.detected_language if isinstance(extracted.metadata, DocumentMetadata) else None
    spans = await asyncio.to_thread(extract_selectors, content, language=language, types=types)
    if not spans:
        return []

    mentions: list[MentionCreate] = []
    seen = set(skip_offsets or ())
    for span in spans:
        key = (span.selector_type, span.start_offset)
        if key in seen or (keep is not None and not keep(span.start_offset, span.end_offset)):
            continue
        seen.add(key)
        selector_entity_id = await _resolve_selector(
            selector_cache,
            entity_repo,
            dataset_id=dataset_id,
            selector_type=span.selector_type,
            selector_subtype=span.selector_subtype,
            normalized_value=span.normalized_value,
            raw_value=span.raw_value,
            region_hint=span.region_hint,
            attributes=span.attributes or None,
        )
        mentions.append(
            _span_to_mention(
                span,
                dataset_ids=extracted.dataset_ids,
                extracted_id=extracted.id,
                content=content,
                entity_id=selector_entity_id,
            )
        )

    return mentions


async def _extract_text_coordinates(
    *,
    dataset_id: str,
    file_id: str,
    extracted,
    location_repo: PostgresLocationRepository,
    keep: Callable[[int, int], bool] | None = None,
    write_mentions: bool = True,
) -> list[MentionCreate]:
    """Pull lat/long out of `ExtractedText.content` -> `location` points + LOCATION mentions.

    Coordinates are an NER-style output: each one becomes an *unresolved*
    `LOCATION` mention (`entity_attribute="coordinate"`, shows on the file text
    view, searchable) plus a `location` row (`source="coordinate_mention"`) so the
    point lands on the map. Points are per copy (the copy's dataset); the mentions are the text's, written
    only when ``write_mentions`` (the text's first pass). Re-run safe: the file's `coordinate_mention` points are
    replaced wholesale. On a corrected text (``keep``) the points are replaced even when
    none are left, and mentions are only added where ``keep`` allows.
    """
    import asyncio

    from pyselectors import extract_coordinates

    content = extracted.content or ""
    if not content.strip():
        return []

    language = extracted.metadata.detected_language if isinstance(extracted.metadata, DocumentMetadata) else None
    coords = await asyncio.to_thread(extract_coordinates, content, language=language)
    if not coords and keep is None:
        return []  # skip the per-file DELETE when there is nothing to write

    await location_repo.replace_file_locations(
        file_id=file_id,
        source=LocationSource.COORDINATE_MENTION,
        rows=[
            LocationCreate(
                file_id=file_id,
                dataset_id=dataset_id,
                latitude=c.latitude,
                longitude=c.longitude,
                source=LocationSource.COORDINATE_MENTION,
                source_id=f"{c.latitude:.6f},{c.longitude:.6f}",
                attributes={"format": c.coordinate_format, "raw": c.raw_value[:120]},
            )
            for c in coords
        ],
    )

    if not write_mentions:
        return []
    return [
        MentionCreate(
            dataset_ids=extracted.dataset_ids,
            entity_id=None,
            mentioned_type=MentionedType.EXTRACTED_TEXT,
            mentioned_id=extracted.id,
            surface_text=c.raw_value,
            entity_type=EntityType.LOCATION,
            entity_attribute="coordinate",
            normalized_value=f"{c.latitude:.6f},{c.longitude:.6f}",
            start_offset=c.start_offset,
            end_offset=c.end_offset,
            context=_context_snippet(content, c.start_offset, c.end_offset),
            extractor=_TEXT_EXTRACTOR,
            extraction_confidence=c.confidence,
        )
        for c in coords
        if keep is None or keep(c.start_offset, c.end_offset)
    ]


async def queue_selector_extraction_enrichments(
    session: "AsyncSession",
    dataset_id: str,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.SELECTOR_EXTRACTION],
) -> int:
    """Queue SELECTOR_EXTRACTION enrichments for the dataset's files in `filetype_groups` (tables only when listed)."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = enrichment_repo.queue_text_readers
        count += await queue(
            dataset_id=dataset_id, enrichment_type=EnrichmentType.SELECTOR_EXTRACTION, filetype_group=group
        )
    await session.commit()
    return count


async def extract_selectors_workflow(
    session: "AsyncSession",
    dataset_id: str,
    batch_size: int = 50,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.SELECTOR_EXTRACTION],
    rescan: bool = False,
) -> int:
    """Extract selectors (email headers + free-text) for every text-bearing file. Returns files processed.

    Run `extract-text` first -- this reads persisted `ExtractedText` rows, it
    doesn't parse source files itself. ``rescan`` revisits already-processed files,
    adding only the body spans their earlier run missed.
    """
    await queue_selector_extraction_enrichments(session=session, dataset_id=dataset_id, filetype_groups=filetype_groups)
    if rescan:
        from sqlalchemy import select

        from cipher.datastores.postgres.tables.file import FileTable

        file_ids = list(
            (await session.execute(select(FileTable.id).where(FileTable.dataset_id == dataset_id))).scalars()
        )
        requeue = PostgresEnrichmentRepository(session=session).requeue
        requeued = 0
        for start in range(0, len(file_ids), 10_000):
            requeued += await requeue(file_ids[start : start + 10_000], EnrichmentType.SELECTOR_EXTRACTION)
        await session.commit()
        logger.info(f"Requeued {requeued} files for a selector rescan")

    repos = _Repos.on(session)
    total = await repos.enrichments.count_pending(
        enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
    )
    count = failed_count = mention_count = 0
    selector_cache: dict[tuple, str] = {}
    processed: set[str] = set()  # texts whose body a copy already scanned

    with tqdm(total=total, desc="Extracting selectors", unit=" file") as pbar:
        while batch := await repos.enrichments.get_pending_batch(
            enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
        ):
            await repos.enrichments.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()
            if not rescan:
                text_ids = await repos.texts.get_text_ids([item.resource["id"] for item in batch])
                processed |= await texts_done(
                    session,
                    text_ids=set(text_ids.values()) - processed,
                    enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
                )

            completed, failed, written = await _extract_or_split(
                batch, repos=repos, selector_cache=selector_cache, processed=processed
            )
            count += completed
            failed_count += failed
            mention_count += written
            pbar.set_postfix(failed=failed_count, mentions=mention_count)
            pbar.update(completed + failed)

    from cipher.orchestration.domain_links import link_domain_selectors

    linked = await link_domain_selectors(session, dataset_id)
    logger.success(
        f"Extracted {mention_count} selector mentions from {count} files ({failed_count} failed); "
        f"linked {linked} websites to organizations"
    )
    return count


async def get_selector_extraction_stats(session: "AsyncSession", dataset_id: str | None = None) -> dict:
    """Enrichment stats for selector extraction."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    return await enrichment_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
    )
