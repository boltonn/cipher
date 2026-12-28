"""Entity + relation extraction workflow (ENTITY_EXTRACTION enrichment).

Runs a chosen extractor over a dataset's extracted text and writes, per
text-bearing file:

* unresolved `person` / `organization` / `location` **mention** rows
  (`entity_attribute = name` or `address`) -- the input `resolve-entities`
  turns into entities. Selector-kind labels (phone, email, ...) are left to
  `extract-selectors`, which normalizes and dedupes them properly.
* **`mention_relationship`** rows for every relation the extractor reports
  between two of those spans. The relation is stored against the two mention
  rows, so it is not lost while the spans are still unresolved;
  `resolve-entities` later promotes it into a `RelationshipCandidate` once
  both endpoints carry an entity.

`--extractor` selects the engine, all run in-process:

* `llm`    -- `pyprompt` LLM pack (entities + relations); needs an `LLM__*` config.
* `gliner` -- GLiNER2.5 entities + ontology-typed relations in one joint pass;
             needs `--gliner-model-dir` (a local checkpoint, loaded offline).
* `nerd`   -- supervised token-classification NER (entities only); needs `--nerd-model-dir`.

Re-runnable: a file with a completed ENTITY_EXTRACTION row is skipped until
`reset-entities` clears it (which also drops the mentions and their relations).
"""

import asyncio
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from loguru import logger
from pyselectors import extract_selectors
from pyselectors.domains import web_host_containing
from pyselectors.extract import email_containing
from sqlalchemy import select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresEntityRepository,
    PostgresExtractedTextRepository,
    PostgresMentionRelationshipRepository,
    PostgresMentionRepository,
)
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import normalize_name, trim_name_span
from cipher.orchestration.content_keys import texts_done
from cipher.orchestration.quoted_copies import QuotedCopies, blank_spans
from cipher.places.address_spans import LabelledSpan, complete_addresses
from cipher.schemas._base.common import ModelDevice
from cipher.schemas.content.extraction import ExtractedText
from cipher.schemas.content.text_correction import correction_filter
from cipher.schemas.graph.mention import Mention, MentionCreate, MentionedType
from cipher.schemas.graph.mention_relationship import MentionRelationshipCreate
from cipher.schemas.graph.ontology import (
    RELATION_LABEL_TO_TYPE,
    EntityType,
    ResolutionPolicy,
    SelectorType,
    mention_target,
)
from cipher.schemas.graph.spans import EntitySpan, RelationSpan
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    EnrichableType,
    EnrichmentType,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_CONTEXT_WINDOW = 80
_PERSISTED_TYPES = {
    EntityType.PERSON,
    EntityType.ORGANIZATION,
    EntityType.PRODUCT,
    EntityType.GROUP,
    EntityType.LOCATION,
}
_EXTRACTORS = ("llm", "gliner", "nerd")
_CONTACT_SELECTORS = {SelectorType.PHONE, SelectorType.EMAIL, SelectorType.DOMAIN}
_TRAILING_FIELD_LABEL = re.compile(
    r"[\s,(]+(?:ph(?:one)?|tel(?:ephone)?|fax|cell|mobile|e-?mail|pager)\.?:?\)?$", re.IGNORECASE
)

# Default span-score floor per extractor, used when --threshold is not passed.
# nerd is 88-99% precise at 0.5 on gold multilingual corpora, so 0.5 stays its floor
# for person names; on noisy real email, organization and place names need more
# (`nerd.model.LABEL_FLOORS`). gliner is zero-shot and genuinely under-confident on
# a lot of real spans; 0.65 trades a bit of recall for meaningfully higher precision.
_DEFAULT_THRESHOLD = {"gliner": 0.65, "nerd": 0.5}
# Files claimed per batch. nerd packs a batch into shared GPU passes (2,000 Enron emails: 33 files/s at 25,
# 53 at 100); the others read one file at a time.
NERD_BATCH_SIZE = 100
DEFAULT_BATCH_SIZE = 25


# --------------------------------------------------------------------------- #
# Extractor abstraction -- one async `extract(content)` per engine            #
# --------------------------------------------------------------------------- #
class _Extractor(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model_label(self) -> str | None: ...

    async def extract(self, content: str) -> tuple[list[EntitySpan], list[RelationSpan]]: ...


class _LlmExtractor:
    """`pyprompt` LLM pack -- entities and relations in one call."""

    name = "llm"

    def __init__(self, model: str | None):
        from pyprompt import PromptRunner, Settings

        settings = Settings()
        self._runner = PromptRunner(settings)
        self._model = model
        self.model_label = model or settings.llm.model

    async def extract(self, content: str) -> tuple[list[EntitySpan], list[RelationSpan]]:
        result = await self._runner.extract_entities(content, model=self._model)
        return list(result.entities), list(result.relations)


class _GlinerExtractor:
    """GLiNER2.5 entities, plus relations from a joint pass unless disabled."""

    name = "gliner"

    def __init__(self, *, gliner_model_dir: str, relations: bool, threshold: float, device: ModelDevice):
        from pygliner.model import GlinerModel

        self._model = GlinerModel(gliner_model_dir, device=device)
        self._relations = relations
        self._threshold = threshold
        self.model_label = gliner_model_dir.rstrip("/").split("/")[-1]

    async def extract(self, content: str) -> tuple[list[EntitySpan], list[RelationSpan]]:
        if not self._relations:
            return await asyncio.to_thread(self._model.infer, content, None, self._threshold), []
        return await asyncio.to_thread(self._model.extract, content, None, None, self._threshold)


class _NerdExtractor:
    """Supervised token-classification NER -- entities only."""

    name = "nerd"

    def __init__(self, *, nerd_model_dir: str, threshold: float, device: ModelDevice):
        from nerd.model import NerdModel

        self._ner = NerdModel(nerd_model_dir, device=device)
        self._threshold = threshold
        self.model_label = nerd_model_dir.rstrip("/").split("/")[-1]

    async def extract(self, content: str) -> tuple[list[EntitySpan], list[RelationSpan]]:
        entities = await asyncio.to_thread(self._ner.infer, content, self._threshold)
        return entities, []

    async def extract_batch(
        self, contents: list[str], *, max_chars: int = 1_000_000
    ) -> list[tuple[list[EntitySpan], list[RelationSpan]]]:
        """Packed passes over many files -- the GPU throughput path.

        Files go to the model in groups of at most `max_chars` characters (a longer file alone), so a batch of
        long documents is tokenized a group at a time instead of all at once.
        """
        groups: list[list[str]] = [[]]
        size = 0
        for content in contents:
            if groups[-1] and size + len(content) > max_chars:
                groups.append([])
                size = 0
            groups[-1].append(content)
            size += len(content)
        results = []
        for group in groups:
            results += await asyncio.to_thread(self._ner.infer_batch, group, self._threshold)
        return [(entities, []) for entities in results]


def _build_extractor(
    extractor: str,
    *,
    model: str | None,
    gliner_model_dir: str | None,
    nerd_model_dir: str | None,
    threshold: float | None,
    relations: bool = True,
    device: ModelDevice = ModelDevice.CPU,
) -> _Extractor:
    if extractor == "llm":
        return _LlmExtractor(model)
    resolved_threshold = threshold if threshold is not None else _DEFAULT_THRESHOLD.get(extractor, 0.5)
    if extractor == "gliner":
        if not gliner_model_dir:
            raise ValueError("extract-entities --extractor gliner needs --gliner-model-dir")
        return _GlinerExtractor(
            gliner_model_dir=gliner_model_dir,
            relations=relations,
            threshold=resolved_threshold,
            device=device,
        )
    if extractor == "nerd":
        if not nerd_model_dir:
            raise ValueError("extract-entities --extractor nerd needs --nerd-model-dir")
        return _NerdExtractor(nerd_model_dir=nerd_model_dir, threshold=resolved_threshold, device=device)
    raise ValueError(f"Unknown --extractor '{extractor}' (choose from {_EXTRACTORS})")


# --------------------------------------------------------------------------- #
# Span -> row mapping                                                         #
# --------------------------------------------------------------------------- #
# Selectors with an exact, validated span, blanked before extraction so a name never runs into one
# (`Central"<dcentral@…`). Domains and plates stay readable: their spans also cover real names
# (`Amazon.com Customer Service`, a `U17 BSC` team).
MASKED_SELECTORS = (
    SelectorType.EMAIL,
    SelectorType.PHONE,
    SelectorType.IP,
    SelectorType.IBAN,
    SelectorType.BANK_CARD,
    SelectorType.IMEI,
    SelectorType.IMSI,
    SelectorType.MAC_ADDRESS,
    SelectorType.CRYPTO_ADDRESS,
    SelectorType.PASSPORT,
    SelectorType.NATIONAL_ID,
    SelectorType.DRIVING_LICENCE,
    SelectorType.SOCIAL_HANDLE,
)


def _masked(extracted: ExtractedText, *, selector_spans: dict[str, list[tuple[int, int]]]) -> str:
    """The text an extractor reads: `MASKED_SELECTORS` blanked, offsets unchanged."""
    return blank_spans(extracted.content, spans=selector_spans.get(extracted.id, []))


def outside_spans(spans: list[tuple[int, int]]) -> Callable[[int, int], bool]:
    """Keep a span unless it overlaps one of these `(start, end)` ranges (quoted copies)."""
    return lambda start, end: not any(start < hi and end > lo for lo, hi in spans)


def both(*keeps: Callable[[int, int], bool] | None) -> Callable[[int, int], bool] | None:
    """A span filter keeping what every given filter keeps."""
    present = [keep for keep in keeps if keep is not None]
    if not present:
        return None
    return lambda start, end: all(keep(start, end) for keep in present)


def _context(content: str, start: int, end: int) -> str:
    """A windowed snippet around a span (or a span pair), for the Review queue."""
    lo = max(0, start - _CONTEXT_WINDOW)
    hi = min(len(content), end + _CONTEXT_WINDOW)
    return content[lo:hi].replace("\n", " ").strip()


def address_length(surface: str) -> int:
    """Length of an address span up to the first line of contact details (`Tel: …`, an email, a website).

    A field label the span ran on into (`…77002⏎Phone`, `(phone`, `⏎Fax:`) is dropped too.
    """
    end = len(surface)
    offset = 0
    for line in surface.splitlines(keepends=True):
        if offset and extract_selectors(line, types=_CONTACT_SELECTORS):
            end = offset
            break
        offset += len(line)
    surface = surface[:end].rstrip()
    while label := _TRAILING_FIELD_LABEL.search(surface):
        surface = surface[: label.start()].rstrip()
    return len(surface)


_QUOTED_DISPLAY_NAME = re.compile(r'"([^"\n]{1,100})"\s*<[^<>\s@]+@[^<>\s]+>')
_SPACED_DASH = re.compile(r"\s+[-\u2013\u2014]\s*|\s*[-\u2013\u2014]\s+")


def _dash_part(content: str, *, lo: int, hi: int, start: int, end: int) -> tuple[int, int]:
    """The ` - `-separated part of `content[lo:hi]` holding `[start, end)`; all of it when the span crosses a dash.

    `"Wexley Greg - Hilltop Boys"` names a person and a team: each span keeps to its own side.
    A hyphen without spaces (`Downey-Hall`) is part of the name.
    """
    cuts = [lo, *(i for m in _SPACED_DASH.finditer(content, lo, hi) for i in (m.start(), m.end())), hi]
    for part_lo, part_hi in zip(cuts[::2], cuts[1::2], strict=True):
        if part_lo <= start and end <= part_hi:
            return part_lo, part_hi
    return lo, hi


def _quoted_display_name(content: str, start: int, end: int) -> tuple[int, int] | None:
    """Offsets of the quoted display name (`"Wexley, Greg"<g@x.com>`) holding `content[start:end]`, if any."""
    line_start = content.rfind("\n", 0, start) + 1
    line_end = content.find("\n", end)
    line = content[line_start : len(content) if line_end == -1 else line_end]
    for match in _QUOTED_DISPLAY_NAME.finditer(line):
        lo, hi = line_start + match.start(1), line_start + match.end(1)
        if lo <= start and end <= hi:
            lo, hi = _dash_part(content, lo=lo, hi=hi, start=start, end=end)
            lead, trail = trim_name_span(content[lo:hi])
            return lo + lead, lo + trail
    return None


# `Greg Wexley/HOU/ECT@ECT`, `Greg Wexley\HOU\ECT`: a Lotus Notes address, the name then its routing
_NOTES_ADDRESS = re.compile(
    r"(?P<name>[A-Z][\w'’.-]*(?: (?:[A-Z][\w'’.-]*|de|del|la|van|von))*)"
    r"(?P<route>(?:[/\\][A-Za-z][\w&.-]*(?: [A-Za-z][\w&.-]*)*)+@[\w.-]+(?: [A-Z][\w&.-]*)?"
    r"|(?:[/\\][A-Z]{2,}){2,})"
)
# a quoted reply header line listing people: `To: Wexley, Greg; Palmer, Don A.`
_HEADER_LIST_LINE = re.compile(
    r"^[ \t>]*(?:From|To|Cc|Bcc|Sent by)[ \t]*:[ \t]*(?P<people>.+)$", re.IGNORECASE | re.MULTILINE
)
_LAST_FIRST = re.compile(
    r"[A-Z][\w'’-]+(?:[ -][A-Z][\w'’-]+)*(?: (?:Jr|Sr|II|III|IV)\.?)?, [A-Z][\w'’-]*\.?(?: [A-Z][\w'’-]*\.?)*"
)
_FULL_NAME = re.compile(r"[A-Z][\w'’.-]*(?: [A-Z][\w'’.-]*)+(?<!Jr)(?<!Jr\.)(?<!Sr)(?<!Sr\.)(?<! [A-Z])(?<! [A-Z]\.)")
_FUNCTION_WORDS = frozenset({"the", "a", "an", "of", "and", "to", "in", "on", "for", "at", "by", "with", "from"})
_BASED_SUFFIX = re.compile(r"[- ]based$", re.IGNORECASE)


def _line_bounds(content: str, start: int, end: int) -> tuple[int, int]:
    line_start = content.rfind("\n", 0, start) + 1
    line_end = content.find("\n", end)
    return line_start, len(content) if line_end == -1 else line_end


def _notes_address(content: str, start: int, end: int) -> tuple[int, int, bool] | None:
    """The Lotus Notes address overlapping `[start, end)`: the name's offsets, and whether the span touches the name."""
    lo, hi = _line_bounds(content, start, end)
    for match in _NOTES_ADDRESS.finditer(content, lo, hi):
        if start < match.end() and end > match.start():
            return match.start("name"), match.end("name"), start < match.end("name")
    return None


def _header_list_entry(content: str, start: int, end: int) -> tuple[int, int] | None:
    """The `Last, First` entry of a quoted From/To/Cc line holding `[start, end)`, if the line lists people that way."""
    lo, hi = _line_bounds(content, start, end)
    line = _HEADER_LIST_LINE.match(content, lo, hi)
    if line is None:
        return None
    people = line.group("people")
    # without `;` separators `Wexley, Greg, Palmer, Don` can't be told apart: only a single entry
    if ";" not in people and people.count(",") > 1:
        return None
    offset = line.start("people")
    for entry in people.split(";"):
        match = _LAST_FIRST.match(entry.strip())
        entry_start = offset + len(entry) - len(entry.lstrip())
        offset += len(entry) + 1
        if match is None:
            continue
        entry_lo, entry_hi = entry_start + match.start(), entry_start + match.end()
        if entry_lo <= start and end <= entry_hi:
            return entry_lo, entry_hi
    return None


# `Eric....sorry`, `Leah Cates........Darrouzett`: a run of dots (or `…`) ends a name -- the next word,
# a dot leader's value or a price is never part of it
_DOT_RUN = re.compile(r"\.{3,}|…")


def _before_dot_run(surface: str) -> tuple[int, int] | None:
    """`(start, end)` in `surface` of its first piece with a letter, cut at dot runs; None if it has no run."""
    if not _DOT_RUN.search(surface):
        return None
    cuts = [0, *(edge for run in _DOT_RUN.finditer(surface) for edge in run.span()), len(surface)]
    for lo, hi in zip(cuts[::2], cuts[1::2], strict=True):
        piece = surface[lo:hi]
        if any(c.isalpha() for c in piece):
            return lo + len(piece) - len(piece.lstrip()), hi - len(piece) + len(piece.rstrip())
    return 0, 0


def _to_mention(
    span: EntitySpan,
    *,
    dataset_ids: list[str],
    extracted_id: str,
    content: str,
    extractor: str,
    model: str | None,
) -> MentionCreate | None:
    """Map one entity span to an unresolved name/address mention, or None to skip it."""
    target = mention_target(span.label)
    if target is None or target.entity_type not in _PERSISTED_TYPES:
        return None
    if target.selector_type is not None or target.resolution == ResolutionPolicy.BY_VALUE:
        return None

    surface, start_offset, end_offset = span.surface_text.strip(), span.start_offset, span.end_offset
    if not surface:
        return None
    # `"Greg Wexley's"` -> `Greg Wexley`: quotes and a possessive aren't part of the name
    if target.attribute == "name" and end_offset - start_offset == len(span.surface_text):
        lead, trail = trim_name_span(span.surface_text)
        surface, start_offset, end_offset = span.surface_text[lead:trail], start_offset + lead, start_offset + trail
    if target.attribute == "name" and (piece := _before_dot_run(surface)):
        lo, hi = piece
        if lo == hi:
            return None
        surface, start_offset, end_offset = surface[lo:hi], start_offset + lo, start_offset + hi
    # `"Wexley, Greg"<g@x.com>` in a quoted reply header: the model stops at the comma, but the
    # quoted display name before an address is the whole name as the sender wrote it
    if target.attribute == "name" and (quoted := _quoted_display_name(content, start_offset, end_offset)):
        start_offset, end_offset = quoted
        surface = content[start_offset:end_offset]
    # `Greg Wexley/HOU/ECT@ECT`: the name is the part before the Notes routing, which names no entity
    if target.attribute == "name" and (notes := _notes_address(content, start_offset, end_offset)):
        name_lo, name_hi, touches_name = notes
        if not touches_name or target.entity_type != EntityType.PERSON:
            return None
        start_offset, end_offset = name_lo, name_hi
        surface = content[start_offset:end_offset]
    # `To: Wexley, Greg; Palmer, Don`: the model often cuts a `Last, First` entry at its comma. A span that is
    # already `First Last` stays: `Greg Wexley, Vice President` is a name and a title
    if (
        target.attribute == "name"
        and target.entity_type == EntityType.PERSON
        and not _FULL_NAME.fullmatch(surface)
        and (entry := _header_list_entry(content, start_offset, end_offset))
    ):
        start_offset, end_offset = entry
        surface = content[start_offset:end_offset]
    # `Houston-based`: the place is Houston
    if target.attribute == "name" and (based := _BASED_SUFFIX.search(surface)):
        surface = surface[: based.start()]
        end_offset = start_offset + len(surface)
    # `1400` (a street number) or `the`: no name at all
    if target.attribute == "name" and (not any(c.isalpha() for c in surface) or surface.lower() in _FUNCTION_WORDS):
        return None
    # an address runs to its postal lines, not on into the phone / email lines under it
    if target.attribute == "address" and end_offset - start_offset == len(surface):
        surface = surface[: address_length(surface)]
        end_offset = start_offset + len(surface)
    # `Udemy.com`, or `Towards` cut from `towardsdatascience.com`: a website is a `domain`
    # selector (the pattern pass records it), never a person/organization name
    if target.attribute == "name" and web_host_containing(content, start_offset, end_offset):
        return None
    # `Robert.Vance@state.md.us` tagged as a person: an email address is a selector (the
    # pattern pass records it), never a person/organization name
    if target.attribute == "name" and email_containing(content, start_offset, end_offset):
        return None

    return MentionCreate(
        dataset_ids=dataset_ids,
        mentioned_type=MentionedType.EXTRACTED_TEXT,
        mentioned_id=extracted_id,
        surface_text=surface,
        entity_type=target.entity_type,
        entity_attribute=target.attribute,
        normalized_value=normalize_name(surface) if target.attribute == "name" else surface,
        start_offset=start_offset,
        end_offset=end_offset,
        context=_context(content, start_offset, end_offset),
        extractor=extractor,
        extraction_model=model,
        extraction_confidence=span.score,
    )


def entity_inheritance(
    old: list[Mention], dataset_names: dict[tuple[str, str], str]
) -> Callable[[MentionCreate], str | None]:
    """How a re-extracted mention keeps the entity its predecessor was resolved to.

    Same span and type first, then the same name in the same text, then a name that
    resolves to exactly one entity across the dataset -- so a rescan never undoes resolution.
    """
    by_span = {(m.start_offset, m.end_offset, str(m.entity_type)): m.entity_id for m in old if m.entity_id}
    by_name: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for m in old:
        if m.entity_id and m.normalized_value:
            by_name[(str(m.entity_type), m.normalized_value)][m.entity_id] += 1

    def entity_for(mention: MentionCreate) -> str | None:
        name = (str(mention.entity_type), mention.normalized_value or "")
        if hit := by_span.get((mention.start_offset, mention.end_offset, str(mention.entity_type))):
            return hit
        if name in by_name:
            return by_name[name].most_common(1)[0][0]
        return dataset_names.get(name)

    return entity_for


class MentionRowRef:
    """Just the mention fields the relation mapper needs."""

    __slots__ = ("id", "start", "end")

    def __init__(self, id: str, start: int, end: int):
        self.id = id
        self.start = start
        self.end = end


def _relations_for_file(
    relations: list[RelationSpan],
    mentions_by_start: dict[int, MentionRowRef],
    *,
    dataset_ids: list[str],
    text_id: str,
    content: str,
    extractor: str,
    model: str | None,
) -> list[MentionRelationshipCreate]:
    """Turn relation spans into `mention_relationship` rows between persisted mentions."""
    out: list[MentionRelationshipCreate] = []
    seen: set[tuple[str, str, str]] = set()
    for rel in relations:
        rel_type = RELATION_LABEL_TO_TYPE.get(rel.label.strip().lower())
        if rel_type is None:
            continue
        head = mentions_by_start.get(rel.head_start)
        tail = mentions_by_start.get(rel.tail_start)
        if head is None or tail is None or head.id == tail.id:
            continue
        key = (head.id, tail.id, rel_type.value)
        if key in seen:
            continue
        seen.add(key)
        lo = min(head.start, tail.start)
        hi = max(head.end, tail.end)
        out.append(
            MentionRelationshipCreate(
                dataset_ids=dataset_ids,
                src_mention_id=head.id,
                dst_mention_id=tail.id,
                relationship_type=rel_type,
                confidence=rel.score,
                text_id=text_id,
                context=_context(content, lo, hi),
                extractor=extractor,
                extraction_model=model,
            )
        )
    return out


def _location_kind(label: str) -> str | None:
    target = mention_target(label)
    if target is None or target.entity_type != EntityType.LOCATION or target.attribute not in ("address", "name"):
        return None
    return "address" if target.attribute == "address" else "place"


def whole_addresses(content: str, spans: list[EntitySpan]) -> list[EntitySpan]:
    """`spans` with each address made one span from house number to postcode and missed US addresses added.

    Models cut addresses short, split them at line breaks, tag their town and state as places and run on into the
    next word (`complete_addresses`); a repaired or found address takes the best score of the pieces it covers.
    """
    kinds = [_location_kind(span.label) for span in spans]
    pieces = [LabelledSpan(s.start_offset, s.end_offset, k) for s, k in zip(spans, kinds, strict=True) if k]
    done = complete_addresses(content, pieces, address="address", place="place")
    if set(done) == set(pieces):
        return spans
    kept = {(s.start_offset, s.end_offset, k): s for s, k in zip(spans, kinds, strict=True) if k}
    out = [span for span, kind in zip(spans, kinds, strict=True) if kind is None]
    for start, end, kind in done:
        if (start, end, kind) in kept:
            out.append(kept[start, end, kind])
            continue
        covered = [
            s.score for s, k in zip(spans, kinds, strict=True) if k and s.start_offset < end and start < s.end_offset
        ]
        out.append(
            EntitySpan(
                surface_text=content[start:end],
                label="location.address",
                start_offset=start,
                end_offset=end,
                score=max(covered, default=1.0),
            )
        )
    return sorted(out, key=lambda s: (s.start_offset, s.end_offset))


def file_mentions(
    *,
    spans: list[EntitySpan],
    dataset_ids: list[str],
    extracted_id: str,
    content: str,
    extractor: str,
    model: str | None,
    entity_for: Callable[[MentionCreate], str | None] | None = None,
    keep: Callable[[int, int], bool] | None = None,
) -> list[MentionCreate]:
    """One text's entity spans as `mention` rows to write (see `persist_file_entities`); addresses made whole first."""
    spans = whole_addresses(content, spans)
    if keep is not None:
        spans = [span for span in spans if keep(span.start_offset, span.end_offset)]
    mentions = [
        m
        for span in spans
        if (
            m := _to_mention(
                span,
                dataset_ids=dataset_ids,
                extracted_id=extracted_id,
                content=content,
                extractor=extractor,
                model=model,
            )
        )
        is not None
    ]
    # two spans widened to one quoted display name are one mention
    mentions = list({(m.start_offset, m.end_offset, m.entity_attribute): m for m in mentions}.values())
    if entity_for is not None:
        for mention in mentions:
            mention.entity_id = entity_for(mention)
    return mentions


async def persist_file_entities(
    *,
    spans: list[EntitySpan],
    relations: list[RelationSpan],
    dataset_ids: list[str],
    extracted_id: str,
    content: str,
    extractor: str,
    model: str | None,
    mention_repo: PostgresMentionRepository,
    relation_repo: PostgresMentionRelationshipRepository,
    persist_relations: bool = True,
    entity_for: Callable[[MentionCreate], str | None] | None = None,
    keep: Callable[[int, int], bool] | None = None,
) -> tuple[int, int]:
    """Write one text's entity spans + relations as `mention` / `mention_relationship` rows (one per span per text).

    Returns `(mentions_written, relations_written)`. Shared by
    `extract_entities_workflow` and the combined `extract_llm_workflow`. ``entity_for``
    pre-resolves each mention (a rescan inheriting its predecessors' entities); ``keep``
    filters spans by offset (a corrected text: `correction_filter`).
    """
    mentions = file_mentions(
        spans=spans,
        dataset_ids=dataset_ids,
        extracted_id=extracted_id,
        content=content,
        extractor=extractor,
        model=model,
        entity_for=entity_for,
        keep=keep,
    )
    saved = await mention_repo.add_mentions_returning(mentions)

    relation_count = 0
    if persist_relations and relations and saved:
        by_start = {
            m.start_offset: MentionRowRef(m.id, m.start_offset, m.end_offset)
            for m in saved
            if m.start_offset is not None and m.end_offset is not None
        }
        rel_rows = _relations_for_file(
            relations,
            by_start,
            dataset_ids=dataset_ids,
            text_id=extracted_id,
            content=content,
            extractor=extractor,
            model=model,
        )
        relation_count = await relation_repo.add_batch(rel_rows)
    return len(saved), relation_count


async def _write_batched_mentions(
    session: "AsyncSession",
    mention_repo: PostgresMentionRepository,
    *,
    batched: dict[str, list[MentionCreate]],
    failed: dict[str, str | BaseException],
    processed: set[str],
) -> int:
    """Insert a batch's mentions at once (caller commits); if that fails, file by file, recording failures.

    Returns mentions written. A file whose insert fails alone is added to `failed` (by enrichment id) and its
    text leaves `processed`, so another copy of it is still read.
    """
    try:
        return await mention_repo.add_mentions_batch([m for ms in batched.values() for m in ms])
    except Exception as e:  # noqa: BLE001 -- retried per file below, so one bad text fails alone
        logger.warning(f"Batched mention insert failed, writing file by file: {e}")
        await session.rollback()
    written = 0
    for enrichment_id, mentions in batched.items():
        try:
            written += await mention_repo.add_mentions_batch(mentions)
            await session.commit()
        except Exception as e:
            logger.error(f"Writing mentions failed for enrichment {enrichment_id}: {e}")
            await session.rollback()
            failed[enrichment_id] = e
            processed.discard(mentions[0].mentioned_id)
    return written


@dataclass(slots=True)
class _Claimed:
    """A claimed batch, its texts and masks, and its model pass running in the background (nerd only)."""

    batch: list
    texts: dict[str, ExtractedText]
    selector_spans: dict[str, list[tuple[int, int]]]
    inference: "asyncio.Task[dict[str, tuple[list[EntitySpan], list[RelationSpan]]]] | None"


async def _infer_all(
    engine: "_NerdExtractor", todo: dict[str, str]
) -> dict[str, tuple[list[EntitySpan], list[RelationSpan]]]:
    """Spans by text id from one batched pass; empty when the pass fails (each file is then read alone)."""
    try:
        return dict(zip(todo, await engine.extract_batch(list(todo.values())), strict=True))
    except Exception as e:  # noqa: BLE001 -- the per-file path below reads each text again
        logger.warning(f"Batched nerd pass failed, falling back to per-file: {e}")
        return {}


async def queue_entity_extraction_enrichments(
    session: "AsyncSession",
    dataset_id: str,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.ENTITY_EXTRACTION],
) -> int:
    """Queue ENTITY_EXTRACTION enrichments for the dataset's files in `filetype_groups` (tables only when listed)."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = enrichment_repo.queue_text_readers
        count += await queue(
            dataset_id=dataset_id, enrichment_type=EnrichmentType.ENTITY_EXTRACTION, filetype_group=group
        )
    await session.commit()
    return count


async def extract_entities_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    extractor: str = "llm",
    batch_size: int | None = None,
    model: str | None = None,
    gliner_model_dir: str | None = None,
    nerd_model_dir: str | None = None,
    threshold: float | None = None,
    persist_relations: bool = True,
    device: ModelDevice = ModelDevice.CPU,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.ENTITY_EXTRACTION],
    rescan: bool = False,
    matching: str | None = None,
) -> int:
    """Run NER + relation extraction over a dataset's text. Returns files processed.

    NER runs once per text, however many copies hold it: a file whose text some copy already
    processed is marked done (`texts_done`). Spans in quoted copies of emails the dataset holds as
    files of their own are dropped when writing (`QuotedCopies`), so a thread's names count once.

    ``rescan`` re-extracts already-processed files: each text's mentions from this
    extractor are replaced (atomically, per file) by fresh ones that inherit their
    predecessors' entities (`entity_inheritance`); hand-corrected texts are left alone,
    and auto-created entities left with no evidence are dropped at the end. ``matching`` (a
    Postgres regular expression) limits a rescan to the texts it matches, e.g. only texts a
    model fix changes.
    """
    batch_size = batch_size or (NERD_BATCH_SIZE if extractor == "nerd" else DEFAULT_BATCH_SIZE)
    engine = _build_extractor(
        extractor,
        model=model,
        gliner_model_dir=gliner_model_dir,
        nerd_model_dir=nerd_model_dir,
        threshold=threshold,
        relations=persist_relations,
        device=device,
    )

    await queue_entity_extraction_enrichments(session=session, dataset_id=dataset_id, filetype_groups=filetype_groups)

    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    mention_repo = PostgresMentionRepository(session=session)
    relation_repo = PostgresMentionRelationshipRepository(session=session)
    dataset_names: dict[tuple[str, str], str] = {}
    if rescan:
        files = select(FileTable.id).where(FileTable.dataset_id == dataset_id)
        if matching:
            files = files.where(
                select(ExtractedTextTable.id)
                .where(ExtractedTextTable.id == FileTable.text_id, ExtractedTextTable.content.regexp_match(matching))
                .exists()
            )
        file_ids = list((await session.execute(files)).scalars())
        logger.info(f"Rescanning {len(file_ids):,} files")
        for start in range(0, len(file_ids), 10_000):
            await enrichment_repo.requeue(file_ids[start : start + 10_000], EnrichmentType.ENTITY_EXTRACTION)
        await session.commit()
        dataset_names = await mention_repo.unambiguous_name_entities(dataset_id=dataset_id, extractor=engine.name)
    quoted_copies = await QuotedCopies.load(session, dataset_id)

    total = await enrichment_repo.count_pending(
        enrichment_type=EnrichmentType.ENTITY_EXTRACTION,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
    )
    count = failed_count = mention_count = relation_count = 0
    processed: set[str] = set()  # texts done in this run

    async def claim_and_infer() -> _Claimed | None:
        """Claim and read the next batch, and start its batched model pass in the background (nerd)."""
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.ENTITY_EXTRACTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
        )
        if not batch:
            return None
        await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
        await session.commit()

        texts = await extracted_text_repo.get_by_file_ids([item.resource["id"] for item in batch])
        if not rescan:
            processed.update(
                await texts_done(
                    session,
                    text_ids={t.id for t in texts.values()} - processed,
                    enrichment_type=EnrichmentType.ENTITY_EXTRACTION,
                )
            )
        selector_spans = await mention_repo.selector_spans(
            [t.id for t in texts.values()], selector_types=MASKED_SELECTORS
        )
        inference = None
        if isinstance(engine, _NerdExtractor):
            todo = {
                t.id: _masked(t, selector_spans=selector_spans)
                for t in texts.values()
                if t.content and t.content.strip() and t.id not in processed
            }
            inference = asyncio.create_task(_infer_all(engine, todo))
        return _Claimed(batch=batch, texts=texts, selector_spans=selector_spans, inference=inference)

    following: _Claimed | None = None
    with tqdm(total=total, desc=f"Extracting entities ({engine.name})", unit=" file") as pbar:
        try:
            following = await claim_and_infer()
            while following is not None:
                claimed = following
                batch, texts, selector_spans = claimed.batch, claimed.texts, claimed.selector_spans
                precomputed = await claimed.inference if claimed.inference is not None else {}
                following = await claim_and_infer()

                completed, failed = [], {}
                # file enrichment id -> its mentions, written in one insert with the batch's completion
                batched: dict[str, list[MentionCreate]] = {}
                for item in batch:
                    file_id = item.resource["id"]
                    try:
                        extracted = texts.get(file_id)
                        content = (extracted.content or "") if extracted is not None else ""
                        if (
                            extracted is None
                            or not content.strip()
                            or extracted.id in processed
                            or (rescan and extracted.is_mentions_corrected)
                        ):
                            completed.append(item.enrichment.id)
                            continue

                        entity_for = keep = None
                        if extracted.is_content_corrected and not rescan:
                            keep = correction_filter(
                                corrected_ranges=extracted.corrected_ranges or [],
                                taken=await mention_repo.text_spans(mentioned_id=extracted.id),
                            )
                        if rescan:
                            old = await mention_repo.extractor_mentions(
                                mentioned_id=extracted.id, extractor=engine.name
                            )
                            await mention_repo.delete_extractor_mentions(
                                mentioned_id=extracted.id, extractor=engine.name
                            )
                            entity_for = entity_inheritance(old, dataset_names)

                        spans, relations = precomputed.get(extracted.id) or await engine.extract(
                            _masked(extracted, selector_spans=selector_spans)
                        )
                        if not rescan and not (persist_relations and relations):
                            batched[item.enrichment.id] = file_mentions(
                                spans=spans,
                                dataset_ids=extracted.dataset_ids,
                                extracted_id=extracted.id,
                                content=content,
                                extractor=engine.name,
                                model=engine.model_label,
                                keep=both(keep, outside_spans(quoted_copies.covered(extracted))),
                            )
                            processed.add(extracted.id)
                            continue
                        written_mentions, written_relations = await persist_file_entities(
                            spans=spans,
                            relations=relations,
                            dataset_ids=extracted.dataset_ids,
                            extracted_id=extracted.id,
                            content=content,
                            extractor=engine.name,
                            model=engine.model_label,
                            mention_repo=mention_repo,
                            relation_repo=relation_repo,
                            persist_relations=persist_relations,
                            entity_for=entity_for,
                            keep=both(keep, outside_spans(quoted_copies.covered(extracted))),
                        )
                        await session.commit()  # a later file's failure rolls back only itself
                        processed.add(extracted.id)
                        mention_count += written_mentions
                        relation_count += written_relations

                        completed.append(item.enrichment.id)
                    except Exception as e:
                        logger.error(f"Entity extraction failed for file {file_id}: {e}")
                        await session.rollback()
                        failed[item.enrichment.id] = e

                if batched:
                    written = await _write_batched_mentions(
                        session, mention_repo, batched=batched, failed=failed, processed=processed
                    )
                    mention_count += written
                    completed += [enrichment_id for enrichment_id in batched if enrichment_id not in failed]
                if completed:
                    await enrichment_repo.mark_completed_batch(completed)
                await enrichment_repo.mark_failed(failed)
                await session.commit()

                count += len(completed)
                failed_count += len(failed)
                pbar.set_postfix(failed=failed_count, mentions=mention_count, relations=relation_count)
                pbar.update(len(completed) + len(failed))
        finally:
            if following is not None and following.inference is not None:
                following.inference.cancel()

    if rescan:
        emptied = await PostgresEntityRepository(session=session).delete_empty_provisional(dataset_id)
        await session.commit()
        logger.info(f"Dropped {emptied} auto-created entities left with no evidence")
    logger.success(
        f"Extracted {mention_count} name/address mentions and {relation_count} mention relations "
        f"from {count} files ({failed_count} failed)"
    )
    return count


async def get_entity_extraction_stats(session: "AsyncSession", dataset_id: str | None = None) -> dict:
    """Enrichment stats for entity extraction."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    return await enrichment_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.ENTITY_EXTRACTION,
    )
