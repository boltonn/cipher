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
duplicating (or discarding Review decisions). A stored span the current patterns now read
longer (`866-555-0142` inside `1-866-555-0142`) is replaced, except in a text an analyst
corrected or checked.
"""

import asyncio
import math
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from multiprocessing import get_context
from types import TracebackType
from typing import TYPE_CHECKING, Self

from loguru import logger
from pyselectors import extract_coordinates, extract_selectors
from pyselectors.normalize import normalize_email
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresEntityRepository,
    PostgresExtractedTextRepository,
    PostgresLocationRepository,
    PostgresMentionRepository,
)
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.content_keys import texts_done
from cipher.orchestration.domain_links import link_domain_selectors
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
from cipher.schemas.graph.selector import SelectorCreate
from cipher.schemas.graph.spans import CoordinateSpan, SelectorSpan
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
_MAX_SCAN_WORKERS = 4

# A mention to write, with the selector its `entity_id` resolves to (None: written as is).
_Pending = tuple[MentionCreate, SelectorCreate | None]
_SelectorKey = tuple[str, SelectorType, str]


def scan_workers() -> int:
    """Worker processes for the text scan: up to four, leaving two cores for Postgres and the database round trips.

    A machine with three cores or fewer scans in the main process.
    """
    cores = os.cpu_count() or 1
    return min(_MAX_SCAN_WORKERS, cores - 2) if cores > 3 else 0


@dataclass(frozen=True, slots=True)
class _ScanJob:
    """One text to scan; ``with_selectors`` is False for a text a copy already scanned (map points only)."""

    text_id: str
    content: str
    language: str | None
    with_selectors: bool


@dataclass(frozen=True, slots=True)
class _Scan:
    """What the pattern scan found in one text."""

    selectors: list[SelectorSpan] = field(default_factory=list)
    coordinates: list[CoordinateSpan] = field(default_factory=list)


def _scan_texts(jobs: list[_ScanJob]) -> dict[str, _Scan]:
    """The pattern scan over some texts (CPU only; runs in a worker process)."""
    return {
        job.text_id: _Scan(
            selectors=extract_selectors(job.content, language=job.language) if job.with_selectors else [],
            coordinates=extract_coordinates(job.content, language=job.language),
        )
        for job in jobs
    }


class TextScanner:
    """Runs the pattern scan in worker processes, or in a thread when there are none (``workers=0``)."""

    def __init__(self, *, workers: int):
        self.workers = workers
        self.pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) if workers else None

    def __enter__(self) -> Self:
        """Start the workers (on first use)."""
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        """Stop the workers."""
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)

    async def scan(self, jobs: list[_ScanJob]) -> dict[str, _Scan]:
        """Scan every job; small slices per worker keep one long text from holding up the batch."""
        if not jobs:
            return {}
        if self.pool is None:
            return await asyncio.to_thread(_scan_texts, jobs)
        loop = asyncio.get_running_loop()
        size = math.ceil(len(jobs) / (self.workers * 4))
        parts = await asyncio.gather(
            *(loop.run_in_executor(self.pool, _scan_texts, jobs[i : i + size]) for i in range(0, len(jobs), size))
        )
        return {text_id: scan for part in parts for text_id, scan in part.items()}


def _language(extracted: ExtractedText) -> str | None:
    return extracted.metadata.detected_language if isinstance(extracted.metadata, DocumentMetadata) else None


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


def _selector_key(selector: SelectorCreate) -> _SelectorKey:
    return selector.dataset_ids[0], selector.selector_type, selector.normalized_value


async def _resolve_selectors(
    pending: list[_Pending], *, entity_repo: PostgresEntityRepository, cache: dict[_SelectorKey, str]
) -> list[MentionCreate]:
    """Point every pending mention at its selector entity: the batch's new values in one bulk get-or-create.

    The per-run cache means a value recurring across thousands of files (quoted reply chains) is looked up once.
    New selectors join the batch's one commit.
    """
    misses: dict[str, list[SelectorCreate]] = {}
    for _, selector in pending:
        if selector is not None and _selector_key(selector) not in cache:
            misses.setdefault(selector.dataset_ids[0], []).append(selector)
    for dataset_id, selectors in misses.items():
        ids = await entity_repo.get_or_create_selectors(selectors)
        cache |= {(dataset_id, selector_type, value): entity_id for (selector_type, value), entity_id in ids.items()}
    return [
        mention if selector is None else mention.model_copy(update={"entity_id": cache[_selector_key(selector)]})
        for mention, selector in pending
    ]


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
    scan: _Scan,
    repos: _Repos,
    has_header_mentions: bool,
    stored_spans: list[tuple[str, str | None, int, int]],
    superseded: list[str],
    processed: set[str],
) -> list[_Pending]:
    """Both selector passes over one file: the mentions to write (the copy's map points are written here).

    The header pass is per copy (its own headers); the body pass runs once per text (`processed`: texts a copy
    already did), apart from the copy's map points, which belong to the copy's dataset.
    """
    file_id = file_resource["id"]
    dataset_id = file_resource["dataset_id"]
    pending: list[_Pending] = []
    if isinstance(extracted.metadata, EmailMetadata) and not has_header_mentions:
        pending += _email_selector_mentions(dataset_id=dataset_id, file_id=file_id, metadata=extracted.metadata)
    if extracted.id in processed:
        await _text_coordinates(
            scan.coordinates,
            dataset_id=dataset_id,
            file_id=file_id,
            extracted=extracted,
            location_repo=repos.locations,
            write_mentions=False,
        )
        return pending
    processed.add(extracted.id)
    keep = (
        correction_filter(
            corrected_ranges=extracted.corrected_ranges or [],
            taken=await repos.mentions.text_spans(mentioned_id=extracted.id),
        )
        if extracted.is_content_corrected
        else None
    )
    reviewed = keep is not None or extracted.is_mentions_corrected or extracted.date_mentions_checked is not None
    replaced = set() if reviewed else _superseded_spans(scan.selectors, stored_spans)
    superseded += replaced
    existing_offsets = {(kind, start) for mention_id, kind, start, _ in stored_spans if mention_id not in replaced}
    pending += _text_selector_mentions(
        scan.selectors, dataset_id=dataset_id, extracted=extracted, skip_offsets=existing_offsets, keep=keep
    )
    pending += [
        (mention, None)
        for mention in await _text_coordinates(
            scan.coordinates,
            dataset_id=dataset_id,
            file_id=file_id,
            extracted=extracted,
            location_repo=repos.locations,
            keep=keep,
            write_mentions=not stored_spans or keep is not None,
        )
    ]
    return pending


@dataclass
class _ReadBatch:
    """One batch's reads, with its pattern scan running in the workers."""

    items: list[EnrichmentBatchItem]
    texts: dict[str, ExtractedText]
    has_header_mentions: set[str]
    stored_spans: dict[str, list[tuple[str, str | None, int, int]]]
    scan: "asyncio.Task[dict[str, _Scan]]"


async def _read_batch(
    items: list[EnrichmentBatchItem], *, repos: _Repos, scanner: TextScanner, processed: set[str]
) -> _ReadBatch:
    """One read of each kind for a batch, and its pattern scan started.

    The scan is not awaited: the caller writes the batch before this one while the workers scan.
    """
    texts = await repos.texts.get_by_file_ids([item.resource["id"] for item in items])
    has_header_mentions = await repos.mentions.with_extractor_mentions(
        mentioned_type=MentionedType.STRUCTURED_FIELD,
        mentioned_ids=[file_id for file_id, text in texts.items() if isinstance(text.metadata, EmailMetadata)],
        extractor=_HEADER_EXTRACTOR,
    )
    unscanned = {text.id for text in texts.values()} - processed
    stored_spans = await repos.mentions.extractor_spans(
        mentioned_type=MentionedType.EXTRACTED_TEXT, mentioned_ids=sorted(unscanned), extractor=_TEXT_EXTRACTOR
    )
    unique_texts = {text.id: text for text in texts.values() if (text.content or "").strip()}
    jobs = [
        _ScanJob(
            text_id=text.id, content=text.content or "", language=_language(text), with_selectors=text.id in unscanned
        )
        for text in unique_texts.values()
    ]
    return _ReadBatch(
        items=items,
        texts=texts,
        has_header_mentions=has_header_mentions,
        stored_spans=stored_spans,
        scan=asyncio.create_task(scanner.scan(jobs)),
    )


async def _write_batch(
    read: _ReadBatch, *, repos: _Repos, selector_cache: dict[_SelectorKey, str], processed: set[str]
) -> tuple[int, int, int]:
    """Record one read batch in one commit: its mentions in one insert.

    Returns `(completed, failed, mentions written)`. A file whose passes raise fails alone; a database
    error propagates, for the caller to roll the batch back.
    """
    items, texts, stored_spans = read.items, read.texts, read.stored_spans
    scans = await read.scan
    pending: list[_Pending] = []
    superseded: list[str] = []
    completed: list[str] = []
    failed: dict[str, str | BaseException] = {}
    for item in items:
        file_id = item.resource["id"]
        try:
            if (extracted := texts.get(file_id)) is not None:
                pending += await _file_mentions(
                    item.resource,
                    extracted=extracted,
                    scan=scans.get(extracted.id, _Scan()),
                    repos=repos,
                    has_header_mentions=file_id in read.has_header_mentions,
                    stored_spans=stored_spans.get(extracted.id, []),
                    superseded=superseded,
                    processed=processed,
                )
            completed.append(item.enrichment.id)
        except SQLAlchemyError:
            raise
        except Exception as e:
            logger.error(f"Selector extraction failed for file {file_id}: {e}")
            failed[item.enrichment.id] = e
    if superseded:
        await repos.session.execute(delete(MentionTable).where(MentionTable.id.in_(superseded)))
    mentions = await _resolve_selectors(pending, entity_repo=repos.entities, cache=selector_cache)
    written = await repos.mentions.add_mentions_batch(mentions)
    if completed:
        await repos.enrichments.mark_completed_batch(completed)
    await repos.enrichments.mark_failed(failed)
    await repos.session.commit()
    return len(completed), len(failed), written


async def _extract_or_split(
    items: list[EnrichmentBatchItem],
    *,
    repos: _Repos,
    scanner: TextScanner,
    selector_cache: dict[_SelectorKey, str],
    processed: set[str],
    read: _ReadBatch | None = None,
) -> tuple[int, int, int]:
    """Write a batch (`read`: its reads done ahead), redone in halves after a database error.

    The halves are read again, down to the one bad file, which fails alone.
    """
    before = set(processed)
    try:
        read = read or await _read_batch(items, repos=repos, scanner=scanner, processed=processed)
        return await _write_batch(read, repos=repos, selector_cache=selector_cache, processed=processed)
    except SQLAlchemyError as e:
        await repos.session.rollback()
        selector_cache.clear()  # the rollback dropped uncommitted selectors the cache points at
        processed.intersection_update(before)
        if len(items) == 1:
            logger.error(f"Selector extraction failed for file {items[0].resource['id']}: {e}")
            await repos.enrichments.mark_failed({items[0].enrichment.id: e})
            await repos.session.commit()
            return 0, 1, 0
        half = len(items) // 2
        totals = [
            await _extract_or_split(
                part, repos=repos, scanner=scanner, selector_cache=selector_cache, processed=processed
            )
            for part in (items[:half], items[half:])
        ]
        return sum(t[0] for t in totals), sum(t[1] for t in totals), sum(t[2] for t in totals)


def _email_selector_mentions(*, dataset_id: str, file_id: str, metadata: EmailMetadata) -> list[_Pending]:
    """One email's header participants as copy-level mentions (`mentioned_id` = the file) of email selectors."""
    pending: list[_Pending] = []
    seen: set[tuple[str, str]] = set()

    for field_path, participant in _email_participants(metadata):
        normalized = normalize_email(participant.value)
        if not normalized or "@" not in normalized:
            continue
        if (field_path, normalized) in seen:
            continue
        seen.add((field_path, normalized))

        selector = SelectorCreate(
            entity_id="",
            dataset_ids=[dataset_id],
            selector_type=SelectorType.EMAIL,
            raw_value=participant.value,
            normalized_value=normalized,
        )
        mention = MentionCreate(
            dataset_ids=[dataset_id],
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
        pending.append((mention, selector))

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
            name_mention = MentionCreate(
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
            pending.append((name_mention, None))

    return pending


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


def _superseded_spans(spans: Sequence[SelectorSpan], stored: list[tuple[str, str | None, int, int]]) -> set[str]:
    """Ids of stored spans that a span found now covers and reaches past, of the same selector type.

    A phone read without its area code, or cut before its letters.
    """
    return {
        mention_id
        for mention_id, kind, start, end in stored
        for span in spans
        if span.selector_type == kind
        and span.start_offset <= start
        and end <= span.end_offset
        and (span.start_offset, span.end_offset) != (start, end)
    }


def _text_selector_mentions(
    spans: Sequence[SelectorSpan],
    *,
    dataset_id: str,
    extracted: ExtractedText,
    skip_offsets: set[tuple[str | None, int]] | None = None,
    keep: Callable[[int, int], bool] | None = None,
) -> list[_Pending]:
    """The `pyselectors.extract_selectors` spans of `ExtractedText.content` as selector mentions.

    Spans whose ``(selector_type, start_offset)`` is in ``skip_offsets`` (already written
    by an earlier run) are skipped, so a re-scan only adds what that run missed; so are
    spans ``keep`` rejects (a corrected text: `correction_filter`).

    Offsets are char positions into `content`, the same contract NER uses. Selector mentions are
    written already resolved (selectors resolve `by_value`), tagged `extractor="selectors"` ->
    `MentionProvenance.PATTERN`.
    """
    content = extracted.content or ""
    pending: list[_Pending] = []
    seen = set(skip_offsets or ())
    for span in spans:
        key = (span.selector_type, span.start_offset)
        if key in seen or (keep is not None and not keep(span.start_offset, span.end_offset)):
            continue
        seen.add(key)
        selector = SelectorCreate(
            entity_id="",
            dataset_ids=[dataset_id],
            selector_type=span.selector_type,
            selector_subtype=span.selector_subtype,
            raw_value=span.raw_value,
            normalized_value=span.normalized_value,
            region_hint=span.region_hint,
            attributes=span.attributes or {},
        )
        mention = _span_to_mention(span, dataset_ids=extracted.dataset_ids, extracted_id=extracted.id, content=content)
        pending.append((mention, selector))
    return pending


async def _text_coordinates(
    coords: Sequence[CoordinateSpan],
    *,
    dataset_id: str,
    file_id: str,
    extracted: ExtractedText,
    location_repo: PostgresLocationRepository,
    keep: Callable[[int, int], bool] | None = None,
    write_mentions: bool = True,
) -> list[MentionCreate]:
    """The lat/long `extract_coordinates` found in `ExtractedText.content` -> `location` points + LOCATION mentions.

    Coordinates are an NER-style output: each one becomes an *unresolved*
    `LOCATION` mention (`entity_attribute="coordinate"`, shows on the file text
    view, searchable) plus a `location` row (`source="coordinate_mention"`) so the
    point lands on the map. Points are per copy (the copy's dataset); the mentions are the text's, written
    only when ``write_mentions`` (the text's first pass). Re-run safe: the file's `coordinate_mention` points are
    replaced wholesale. On a corrected text (``keep``) the points are replaced even when
    none are left, and mentions are only added where ``keep`` allows.
    """
    content = extracted.content or ""
    if not content.strip() or (not coords and keep is None):
        return []  # skip the per-file DELETE when there is nothing to write

    await location_repo.replace_file_locations(
        file_id=file_id,
        source=LocationSource.COORDINATE_MENTION,
        rows=[
            LocationCreate(
                file_id=file_id,
                dataset_ids=[dataset_id],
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
    batch_size: int = 500,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.SELECTOR_EXTRACTION],
    rescan: bool = False,
    workers: int | None = None,
) -> int:
    """Extract selectors (email headers + free-text) for every text-bearing file. Returns files processed.

    Run `extract-text` first -- this reads persisted `ExtractedText` rows, it
    doesn't parse source files itself. ``rescan`` revisits already-processed files,
    adding only the body spans their earlier run missed. ``workers`` processes run the
    pattern scan (default `scan_workers()`; 0 scans in this process).
    """
    await queue_selector_extraction_enrichments(session=session, dataset_id=dataset_id, filetype_groups=filetype_groups)
    if rescan:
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
    selector_cache: dict[_SelectorKey, str] = {}
    processed: set[str] = set()  # texts whose body a copy already scanned

    batch_size = min(batch_size, math.ceil(total / 4) or 1)  # a small run shows its pace apart from its start-up too
    with (
        TextScanner(workers=scan_workers() if workers is None else workers) as scanner,
        tqdm(total=total, desc="Extracting selectors", unit=" file") as pbar,
    ):

        async def claim_and_read() -> _ReadBatch | None:
            """Claim the next batch and read it; its scan runs while the batch before it is written."""
            batch = await repos.enrichments.get_pending_batch(
                enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
                enrichable_type=EnrichableType.FILE,
                batch_size=batch_size,
                dataset_id=dataset_id,
            )
            if not batch:
                return None
            await repos.enrichments.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()
            if not rescan:
                text_ids = await repos.texts.get_text_ids([item.resource["id"] for item in batch])
                processed.update(
                    await texts_done(
                        session,
                        text_ids=set(text_ids.values()) - processed,
                        enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
                    )
                )
            return await _read_batch(batch, repos=repos, scanner=scanner, processed=processed)

        following: _ReadBatch | None = None
        try:
            current = await claim_and_read()
            while current is not None:
                following = await claim_and_read()
                completed, failed, written = await _extract_or_split(
                    current.items,
                    repos=repos,
                    scanner=scanner,
                    selector_cache=selector_cache,
                    processed=processed,
                    read=current,
                )
                count += completed
                failed_count += failed
                mention_count += written
                pbar.set_postfix(failed=failed_count, mentions=mention_count)
                pbar.update(completed + failed)
                current, following = following, None
        finally:
            if following is not None:
                following.scan.cancel()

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
