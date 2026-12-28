"""Pure-logic tests for entity + relation span mapping (no DB, no models)."""

import pytest

from cipher.datastores.postgres.repositories.mention_relationship import _legal_endpoints
from cipher.orchestration.extract_entities import (
    MentionRowRef,
    _build_extractor,
    _relations_for_file,
    _to_mention,
)
from cipher.schemas.graph.ontology import EntityType, RelationshipType
from cipher.schemas.graph.spans import EntitySpan, RelationSpan


def test_to_mention_maps_org_span():
    span = EntitySpan(surface_text="Acme Corp", label="organization", start_offset=10, end_offset=19, score=0.9)
    m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content="x" * 100, extractor="gliner", model="g")
    assert m is not None
    assert m.entity_type == EntityType.ORGANIZATION
    assert m.entity_attribute == "name"
    assert m.normalized_value == "acme"  # legal form is not part of the name key
    assert (m.start_offset, m.end_offset) == (10, 19)
    assert m.extractor == "gliner"


@pytest.mark.parametrize("written", ["Greg Wexley's", '"Greg Wexley"', "«Greg Wexley»", "'Greg Wexley’s'"])
def test_to_mention_trims_quotes_and_possessive_into_one_name_group(written):
    content = f"met {written} today"
    span = EntitySpan(surface_text=written, label="person", start_offset=4, end_offset=4 + len(written), score=0.9)
    m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content=content, extractor="g", model="g")
    assert m is not None
    assert m.surface_text == "Greg Wexley" == content[m.start_offset : m.end_offset]
    assert m.normalized_value == "greg wexley"


def test_to_mention_widens_a_name_cut_at_the_comma_of_a_quoted_display_name():
    """`> To: "Wexley, Greg"<gwexley04@gmail.com>`: the model tags `Wexley` only; the name is the quoted text."""
    content = '> From: "Seaview Admissions"<admit@example.edu>\n> To: "Wexley, Greg"<gwexley04@gmail.com>\n'
    start = content.index("Wexley,")
    span = EntitySpan(surface_text="Wexley", label="person", start_offset=start, end_offset=start + 6, score=0.9)
    m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content=content, extractor="g", model="g")
    assert m is not None
    assert m.surface_text == "Wexley, Greg" == content[m.start_offset : m.end_offset]


def test_to_mention_widens_a_quoted_display_name_only_to_its_side_of_a_spaced_dash():
    """`"Wexley Greg - Hilltop Boys"<g@x.com>` names a person and a team: each span keeps its own side."""
    content = '> Cc: "Wexley Greg - Hilltop Boys" <gwexley04@gmail.com>, "Downey-Wexley Zoe" <zoe@example.org>\n'

    def tagged(surface: str, label: str):
        start = content.index(surface)
        span = EntitySpan(surface_text=surface, label=label, start_offset=start, end_offset=start + len(surface))
        m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content=content, extractor="g", model="g")
        assert m is not None and m.surface_text == content[m.start_offset : m.end_offset]
        return m.surface_text

    assert tagged("Wexley", "person") == "Wexley Greg"
    assert tagged("Hilltop Boys", "organization") == "Hilltop Boys"
    assert tagged("Wexley Greg - Hilltop", "person") == "Wexley Greg - Hilltop Boys"
    assert tagged("Downey", "person") == "Downey-Wexley Zoe"


def test_to_mention_keeps_an_unquoted_comma_name_as_tagged():
    content = "Dear Wexley, thanks for the note"
    span = EntitySpan(surface_text="Wexley", label="person", start_offset=5, end_offset=11, score=0.9)
    m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content=content, extractor="g", model="g")
    assert m is not None and m.surface_text == "Wexley"


def test_to_mention_skips_selector_and_unknown_labels():
    assert (
        _to_mention(
            EntitySpan(surface_text="+1 555 0100", label="phone number", start_offset=0, end_offset=11),
            dataset_ids=["d"],
            extracted_id="x",
            content="+1 555 0100",
            extractor="llm",
            model=None,
        )
        is None
    )
    assert (
        _to_mention(
            EntitySpan(surface_text="Tuesday", label="date", start_offset=0, end_offset=7),
            dataset_ids=["d"],
            extracted_id="x",
            content="Tuesday",
            extractor="llm",
            model=None,
        )
        is None
    )


def test_relations_map_to_mention_rows_by_offset():
    refs = {10: MentionRowRef("head", 10, 14), 40: MentionRowRef("tail", 40, 48)}
    rels = [
        RelationSpan(label="employed by", head_text="John", tail_text="Acme", head_start=10, tail_start=40, score=0.7)
    ]
    rows = _relations_for_file(
        rels, refs, dataset_ids=["d"], text_id="x", content="y" * 100, extractor="llm", model="m"
    )
    assert len(rows) == 1
    assert (rows[0].src_mention_id, rows[0].dst_mention_id) == ("head", "tail")
    assert rows[0].relationship_type == RelationshipType.EMPLOYED_BY
    assert rows[0].confidence == pytest.approx(0.7)


def test_relations_dropped_when_endpoint_missing_or_label_unknown():
    refs = {10: MentionRowRef("head", 10, 14)}
    assert (
        _relations_for_file(
            [RelationSpan(label="employed by", head_text="a", tail_text="b", head_start=10, tail_start=99, score=0.5)],
            refs,
            dataset_ids=["d"],
            text_id="x",
            content="z" * 100,
            extractor="llm",
            model="m",
        )
        == []
    )
    refs2 = {10: MentionRowRef("head", 10, 14), 40: MentionRowRef("tail", 40, 48)}
    assert (
        _relations_for_file(
            [RelationSpan(label="frobnicates", head_text="a", tail_text="b", head_start=10, tail_start=40, score=0.5)],
            refs2,
            dataset_ids=["d"],
            text_id="x",
            content="z" * 100,
            extractor="llm",
            model="m",
        )
        == []
    )


def test_build_extractor_requires_model_dirs():
    with pytest.raises(ValueError, match="gliner-model-dir"):
        _build_extractor("gliner", model=None, gliner_model_dir=None, nerd_model_dir=None, threshold=0.5)
    with pytest.raises(ValueError, match="nerd-model-dir"):
        _build_extractor("nerd", model=None, gliner_model_dir=None, nerd_model_dir=None, threshold=0.5)
    with pytest.raises(ValueError, match="Unknown"):
        _build_extractor("bogus", model=None, gliner_model_dir=None, nerd_model_dir=None, threshold=0.5)


def test_legal_endpoints_direction_and_symmetry():
    # directed, correct way round
    assert _legal_endpoints(RelationshipType.EMPLOYED_BY, "p", "o", EntityType.PERSON, EntityType.ORGANIZATION) == (
        "p",
        "o",
    )
    # directed, wrong way round -> rejected (not symmetric)
    assert _legal_endpoints(RelationshipType.EMPLOYED_BY, "o", "p", EntityType.ORGANIZATION, EntityType.PERSON) is None
    # symmetric -> accepted regardless of order
    assert _legal_endpoints(RelationshipType.FAMILY_OF, "a", "b", EntityType.PERSON, EntityType.PERSON) == ("a", "b")
    # endpoints not permitted for the type at all
    assert _legal_endpoints(RelationshipType.FAMILY_OF, "a", "b", EntityType.PERSON, EntityType.ORGANIZATION) is None


def _old(start, end, value, entity_id, entity_type="person"):
    from types import SimpleNamespace

    return SimpleNamespace(
        start_offset=start, end_offset=end, normalized_value=value, entity_id=entity_id, entity_type=entity_type
    )


def _new(start, end, value, entity_type="person"):
    from cipher.schemas.graph.mention import MentionCreate

    return MentionCreate(
        dataset_ids=["d"],
        mentioned_type="EXTRACTED_TEXT",
        mentioned_id="x",
        surface_text=value,
        entity_type=entity_type,
        entity_attribute="name",
        normalized_value=value,
        start_offset=start,
        end_offset=end,
    )


def test_rescan_keeps_entity_of_the_same_span():
    """A span re-found at the same offsets keeps its entity."""
    from cipher.orchestration.extract_entities import entity_inheritance

    entity_for = entity_inheritance([_old(10, 21, "petra vasko", "petra")], {})
    assert entity_for(_new(10, 21, "petra vasko")) == "petra"


def test_rescan_repairs_a_fragment_to_the_names_entity():
    """`a Vasko` (unresolved) and `Petra Vasko` (resolved) become one whole `Petra Vasko` on that entity."""
    from cipher.orchestration.extract_entities import entity_inheritance

    old = [_old(10, 21, "petra vasko", "petra"), _old(54, 61, "a vasko", None), _old(50, 61, "petra vasko", "petra")]
    entity_for = entity_inheritance(old, {})
    assert entity_for(_new(50, 61, "petra vasko")) == "petra"
    assert entity_for(_new(90, 101, "petra vasko")) == "petra"  # same name elsewhere in the text


def test_rescan_falls_back_to_dataset_wide_unambiguous_name():
    """A name new to this text takes the one entity it resolves to dataset-wide; type must match."""
    from cipher.orchestration.extract_entities import entity_inheritance

    entity_for = entity_inheritance([], {("person", "bea norvik"): "bea"})
    assert entity_for(_new(0, 10, "bea norvik")) == "bea"
    assert entity_for(_new(0, 10, "bea norvik", entity_type="organization")) is None
    assert entity_for(_new(0, 5, "kinsale")) is None


def test_address_stops_at_contact_lines():
    """An address span ends before the phone / email lines under it."""
    from cipher.orchestration.extract_entities import address_length

    surface = "4820 Walnut Street\n\nPittsburgh, PA 15213\n\nTel: 412.555.0163"
    assert surface[: address_length(surface)] == "4820 Walnut Street\n\nPittsburgh, PA 15213"
    assert address_length("Unter den Linden 77\n10117 Berlin") == len("Unter den Linden 77\n10117 Berlin")


def test_nerd_batch_is_split_by_characters():
    """A batch of long texts goes to the model in groups under the character budget, results in order."""
    import asyncio

    from cipher.orchestration.extract_entities import _NerdExtractor

    groups: list[list[str]] = []

    class FakeNer:
        def infer_batch(self, texts, threshold):
            groups.append(texts)
            return [[len(t)] for t in texts]

    extractor = _NerdExtractor.__new__(_NerdExtractor)
    extractor._ner, extractor._threshold = FakeNer(), 0.5  # ty: ignore[invalid-assignment]
    texts = ["a" * 60, "b" * 50, "c" * 10, "d" * 200, "e" * 5]
    results = asyncio.run(extractor.extract_batch(texts, max_chars=100))
    assert [len(g) for g in groups] == [1, 2, 1, 1]  # 60 | 50+10 | 200 alone | 5
    assert [spans for spans, _ in results] == [[60], [50], [10], [200], [5]]


def test_batched_mentions_fall_back_to_one_file_at_a_time():
    """When the batch insert fails, each file is written alone and only the bad one fails."""
    import asyncio

    from cipher.orchestration.extract_entities import _write_batched_mentions

    class Session:
        commits = 0

        async def commit(self):
            Session.commits += 1

        async def rollback(self):
            pass

    class Repo:
        async def add_mentions_batch(self, mentions):
            if len(mentions) > 1 or mentions[0].mentioned_id == "bad-text":
                raise ValueError("insert failed")
            return len(mentions)

    def mention(text_id):
        return type("M", (), {"mentioned_id": text_id})()

    failed: dict = {}
    processed = {"good-text", "bad-text"}
    written = asyncio.run(
        _write_batched_mentions(
            Session(),  # ty: ignore[invalid-argument-type]
            Repo(),  # ty: ignore[invalid-argument-type]
            batched={"e1": [mention("good-text")], "e2": [mention("bad-text")]},
            failed=failed,
            processed=processed,
        )
    )
    assert written == 1 and list(failed) == ["e2"] and processed == {"good-text"}
    assert Session.commits == 1  # the good file, on its own


def _tagged(content: str, surface: str, label: str = "person", nth: int = 0):
    start = -1
    for _ in range(nth + 1):
        start = content.index(surface, start + 1)
    span = EntitySpan(surface_text=surface, label=label, start_offset=start, end_offset=start + len(surface))
    m = _to_mention(span, dataset_ids=["d"], extracted_id="x", content=content, extractor="g", model="g")
    assert m is None or m.surface_text == content[m.start_offset : m.end_offset]
    return m


@pytest.mark.parametrize(
    "surface",
    ["Greg Wexley/HOU/ECT@ECT", "Greg Wexley", "Wexley/HOU/ECT@ECT", "Greg A Wexley/Corp/Seaview@Seaview"],
)
def test_a_lotus_notes_address_keeps_only_the_name(surface):
    content = "To: Greg Wexley/HOU/ECT@ECT, Greg A Wexley/Corp/Seaview@Seaview, Zoe Downey\\CAL\\ECT\n"
    m = _tagged(content, surface)
    assert m is not None and m.surface_text in {"Greg Wexley", "Greg A Wexley"}


def test_notes_routing_alone_is_no_entity():
    content = "cc: Zoe Downey/Hilltop Media@Hilltop Media, Greg Wexley\\CAL\\ECT\n"
    assert _tagged(content, "Media@Hilltop Media", "organization") is None
    assert _tagged(content, "Greg Wexley\\CAL\\ECT").surface_text == "Greg Wexley"


def test_slashed_first_names_are_not_a_notes_address():
    content = "Greg/Zoe/Don: please advise.\n"
    assert _tagged(content, "Greg/Zoe/Don").surface_text == "Greg/Zoe/Don"


@pytest.mark.parametrize("surface", ["Wexley", "Greg A.", "Wexley, Greg A."])
def test_a_last_first_entry_of_a_header_line_is_one_name(surface):
    content = "From: Palmer, Don\nTo: Downey Jr., Zoe; Wexley, Greg A.; Hilltop, Ann (PR)\nSubject: hi\n"
    m = _tagged(content, surface)
    assert m is not None and m.surface_text == "Wexley, Greg A." and m.normalized_value == "greg a wexley"
    assert _tagged(content, "Downey Jr").surface_text == "Downey Jr., Zoe"
    assert _tagged(content, "Ann").surface_text == "Hilltop, Ann"
    assert _tagged(content, "Don").surface_text == "Palmer, Don"


def test_a_comma_list_without_semicolons_is_left_as_tagged():
    content = "To: Wexley, Greg, Palmer, Don\n"
    assert _tagged(content, "Greg").surface_text == "Greg"


@pytest.mark.parametrize(
    ("surface", "label", "kept"),
    [("1400", "location", None), ("the", "organization", None), ("Houston-based", "location", "Houston")],
)
def test_junk_names_are_dropped_or_trimmed(surface, label, kept):
    content = f"at {surface} today"
    m = _tagged(content, surface, label)
    assert (m.surface_text if m else None) == kept


@pytest.mark.parametrize(
    ("surface", "label", "kept"),
    [
        ("Greg....sorry", "person", "Greg"),
        ("Greg Wexley.................Millbrook", "person", "Greg Wexley"),
        ("Hilltop Suites Pittsburgh..........$77.00", "organization", "Hilltop Suites Pittsburgh"),
        ("....Wexley", "person", "Wexley"),
        ("Wexley…we", "person", "Wexley"),
        ("..........127", "organization", None),
        ("G. W. Wexley", "person", "G. W. Wexley"),
    ],
)
def test_a_run_of_dots_ends_a_name(surface, label, kept):
    m = _tagged(f"Hey {surface} and more", surface, label)
    assert (m.surface_text if m else None) == kept
    if m:
        assert m.end_offset - m.start_offset == len(kept)


def test_a_full_name_before_a_title_is_not_widened():
    content = "From: Greg Wexley, Executive Vice President\n"
    assert _tagged(content, "Greg Wexley").surface_text == "Greg Wexley"


@pytest.mark.parametrize("tail", ["\nPhone", " (phone", "\nFax:", "\nTel.", ", Mobile"])
def test_address_drops_a_trailing_field_label(tail):
    from cipher.orchestration.extract_entities import address_length

    surface = f"4820 Walnut Street\nPittsburgh, PA 15213{tail}"
    assert surface[: address_length(surface)] == "4820 Walnut Street\nPittsburgh, PA 15213"


def test_to_mention_keeps_products_and_groups():
    content = "Moved our backups to Google Cloud before the Chess Club meeting."
    for surface, label, entity_type in [
        ("Google Cloud", "product.name", "product"),
        ("Chess Club", "group.name", "group"),
    ]:
        start = content.index(surface)
        mention = _to_mention(
            EntitySpan(surface_text=surface, label=label, start_offset=start, end_offset=start + len(surface)),
            dataset_ids=["d"],
            extracted_id="x",
            content=content,
            extractor="nerd",
            model=None,
        )
        assert mention is not None and mention.entity_type == entity_type and mention.surface_text == surface
