"""Pure-logic tests for the free-text selector pass (no DB, no models)."""

from typing import cast

from pyselectors import extract_selectors

from cipher.datastores.postgres.repositories import PostgresEntityRepository
from cipher.orchestration.extract_selectors import (
    TextScanner,
    _context_snippet,
    _resolve_selectors,
    _ScanJob,
    _span_to_mention,
    _text_selector_mentions,
)
from cipher.schemas.content.extraction import ExtractedText
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import EntityType, SelectorSubtype, SelectorType
from cipher.schemas.graph.spans import SelectorSpan


def _span(**kw) -> SelectorSpan:
    base = SelectorSpan(
        selector_type=SelectorType.PHONE,
        raw_value="+1 415 555 2671",
        normalized_value="+14155552671",
        start_offset=10,
        end_offset=25,
        confidence=0.72,
    )
    return base.model_copy(update=kw)


def test_context_snippet_windows_and_collapses_newlines():
    """Context snippet windows and collapses newlines."""
    content = "abc\n" * 40
    snippet = _context_snippet(content, 60, 64)
    assert "\n" not in snippet
    assert len(snippet) <= 4 + 80 + 80


def test_span_to_mention_carries_offsets_and_confidence():
    """Span to mention carries offsets and confidence."""
    content = "x" * 100
    m = _span_to_mention(_span(), dataset_ids=["d"], extracted_id="x", content=content, entity_id="sel1")
    assert m.entity_id == "sel1"
    assert m.mentioned_type is MentionedType.EXTRACTED_TEXT
    assert m.entity_type is EntityType.SELECTOR
    assert m.entity_attribute == "value"
    assert (m.start_offset, m.end_offset) == (10, 25)
    assert m.selector_type is SelectorType.PHONE
    assert m.extractor == "selectors"
    assert m.extraction_confidence == 0.72


def test_span_to_mention_preserves_subtype():
    """Span to mention preserves subtype."""
    m = _span_to_mention(
        _span(
            selector_type=SelectorType.CRYPTO_ADDRESS,
            selector_subtype=SelectorSubtype.BTC_ADDRESS,
            raw_value="bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4",
            normalized_value="bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4",
        ),
        dataset_ids=["d"],
        extracted_id="x",
        content="y" * 200,
        entity_id="sel2",
    )
    assert m.selector_subtype is SelectorSubtype.BTC_ADDRESS


def test_span_to_mention_unresolved_when_no_entity():
    """Span to mention unresolved when no entity."""
    m = _span_to_mention(_span(), dataset_ids=["d"], extracted_id="x", content="z" * 100)
    assert m.entity_id is None


def _run_text_pass(content: str, skip_offsets=None):
    extracted = cast(
        ExtractedText, type("X", (), {"id": "x", "content": content, "metadata": None, "dataset_ids": ["d"]})()
    )
    return [
        mention
        for mention, _ in _text_selector_mentions(
            extract_selectors(content), dataset_id="d", extracted=extracted, skip_offsets=skip_offsets
        )
    ]


def test_every_repeat_of_an_address_is_kept():
    """A reply chain quoting one address 12 times marks all 12, not the first few."""
    content = "".join(f"On Fri, Jul {day}, 2025 Petra Vasko <petra.k.vasko@gmail.com> wrote:\n" for day in range(12))
    written = _run_text_pass(content)
    assert len([m for m in written if m.normalized_value == "petra.k.vasko@gmail.com"]) == 12


def test_rescan_only_adds_missing_spans():
    """Spans an earlier run wrote are skipped, so a rescan never duplicates."""
    content = "a@example.com and b@example.com"
    first = _run_text_pass(content)
    done = {(m.selector_type, m.start_offset) for m in first if m.normalized_value == "a@example.com"}
    second = _run_text_pass(content, skip_offsets=done)
    assert {m.normalized_value for m in second} == {m.normalized_value for m in first} - {"a@example.com"}


class _FakeEntities:
    def __init__(self):
        self.calls: list[list[str]] = []

    async def get_or_create_selectors(self, selectors):
        self.calls.append([s.normalized_value for s in selectors])
        return {(s.selector_type, s.normalized_value): f"sel:{s.normalized_value}" for s in selectors}


async def test_selectors_resolve_in_bulk_and_once_per_run():
    """A batch's new selectors are one bulk call; a value the run already resolved is never looked up again."""
    content = "a@example.com, b@example.com and a@example.com again"
    extracted = cast(
        ExtractedText, type("X", (), {"id": "x", "content": content, "metadata": None, "dataset_ids": ["d"]})()
    )
    pending = _text_selector_mentions(extract_selectors(content), dataset_id="d", extracted=extracted)
    entities = _FakeEntities()
    cache: dict = {}
    repo = cast(PostgresEntityRepository, entities)
    mentions = await _resolve_selectors(pending, entity_repo=repo, cache=cache)
    assert [m.entity_id for m in mentions] == ["sel:a@example.com", "sel:b@example.com", "sel:a@example.com"]
    await _resolve_selectors(pending, entity_repo=repo, cache=cache)
    assert len(entities.calls) == 1


async def test_scanner_workers_match_inline_scan():
    """Worker processes find exactly what the in-process scan finds."""
    jobs = [
        _ScanJob(
            text_id=str(i),
            content=f"call +1 415 555 26{i:02d} or mail w{i}@example.com",
            language=None,
            with_selectors=i % 2 == 0,
        )
        for i in range(12)
    ]
    with TextScanner(workers=0) as inline, TextScanner(workers=2) as pooled:
        assert await inline.scan(jobs) == await pooled.scan(jobs)


def test_a_longer_read_replaces_the_stored_short_span():
    from pyselectors import extract_selectors

    from cipher.orchestration.extract_selectors import _superseded_spans
    from cipher.schemas.graph.ontology import SelectorType

    text = "Call 1-866-555-0142 today"
    spans = [s for s in extract_selectors(text) if s.selector_type == SelectorType.PHONE]
    start = text.index("866")
    stored = [
        ("short", SelectorType.PHONE, start, start + len("866-555-0142")),
        ("same", SelectorType.PHONE, spans[0].start_offset, spans[0].end_offset),
        ("other type", SelectorType.EMAIL, start, start + 3),
    ]
    assert _superseded_spans(spans, stored) == {"short"}
