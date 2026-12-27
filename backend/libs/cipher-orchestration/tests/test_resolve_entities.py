"""Pure-logic tests for the resolve-entities sweep helpers (no DB)."""

from datetime import UTC, datetime

from cipher.orchestration.entity_resolution import ScoredCandidate
from cipher.orchestration.resolve_entities import (
    _can_create,
    _decide_name_type,
    _EntityRow,
    _group_name,
    _is_meaningful_name,
    _keeper,
    _mention_scoring_input,
    _name_words,
    _NameTags,
    _person_spellings,
    _plan,
    _provenance_for_group,
    _unit_order,
)
from cipher.schemas.graph.entity_match import EntityMatchMethod
from cipher.schemas.graph.entity_resolution import DEFAULT_RESOLUTION_CONFIG, ResolutionBand
from cipher.schemas.graph.ontology import EntityType

CFG = DEFAULT_RESOLUTION_CONFIG


def _group(**kw):
    g = {
        "entity_type": EntityType.PERSON,
        "normalized_value": "greg wexley",
        "mention_ids": ["m1", "m2", "m3"],
        "surface_texts": ["Greg Wexley", "Greg Wexley", "greg wexley"],
        "from_structured": False,
    }
    g.update(kw)
    return g


def _sc(score, band, *, vetoed=False, eid="e1"):
    return ScoredCandidate(
        entity_id=eid,
        score=score,
        vetoed=vetoed,
        features=[],
        match_method=EntityMatchMethod.SELECTOR_BLOCKING,
        blocked_by=("selector",),
        band=band,
    )


def test_group_name_is_the_best_spelling_not_the_most_common():
    """Well-formed casing beats frequency; the group's own (header) spelling beats both."""
    assert _group_name(_group(surface_texts=["greg wexley", "greg wexley", "Greg Wexley"])) == "Greg Wexley"
    own = _group(surface_texts=["Greg Wexley", "Greg Wexley", "Gregory Wexley"], own_surface_texts=["Gregory Wexley"])
    assert _group_name(own) == "Gregory Wexley"


def test_one_word_given_name_never_creates():
    """`Daniel` (even tagged an organization) could be any of the Daniels; `Trump` / `Marcie` / `Apple` can."""
    words = _name_words(["Daniel Park", "Daniel Smith", "Donald Trump", "Ivanka Trump", "Eric Trump"])
    assert words.given >= {"daniel", "donald"} and "trump" not in words.given
    assert "daniel" in words.shared_given and "donald" not in words.shared_given
    many = ["m"] * 50
    assert not _can_create(_group(normalized_value="daniel", mention_ids=many), CFG, words.given)
    assert _can_create(_group(normalized_value="trump", mention_ids=many), CFG, words.given)
    assert _can_create(_group(normalized_value="marcie", mention_ids=many), CFG, words.given)
    assert not _can_create(_group(normalized_value="daniel", entity_type=EntityType.ORGANIZATION), CFG, words.given)
    assert _can_create(_group(normalized_value="apple", entity_type=EntityType.ORGANIZATION), CFG, words.given)
    assert _plan(_group(normalized_value="daniel"), [], CFG, words.given) == "left"


def test_unit_order_ignores_arrival_order():
    """More mentions, then more words, then the key."""
    groups = [
        _group(normalized_value="petra vasko", mention_ids=["m"] * 3),
        _group(normalized_value="medium", mention_ids=["m"] * 9),
        _group(normalized_value="ann lee", mention_ids=["m"] * 3),
    ]
    order = [g["normalized_value"] for g in sorted(groups, key=_unit_order)]
    assert order == ["medium", "ann lee", "petra vasko"]
    assert order == [g["normalized_value"] for g in sorted(reversed(groups), key=_unit_order)]


_CREATED = datetime(2026, 1, 1, tzinfo=UTC)


def test_keeper_ties_break_by_name_not_row_order():
    rows = [
        _EntityRow("b", EntityType.PERSON, "Greg Wexley", "greg wexley", False, 3, _CREATED),
        _EntityRow("a", EntityType.PERSON, "GREG WEXLEY", "greg wexley", False, 3, _CREATED),
    ]
    assert _keeper(rows).id == _keeper(list(reversed(rows))).id


def test_provenance_reflects_structured_flag():
    """A group with a structured-field mention scores off the email-header prior."""
    assert _provenance_for_group(_group(from_structured=True)) == "email_header"
    assert _provenance_for_group(_group(from_structured=False)) == "text"


def test_scoring_input_carries_group_fields():
    """The scorer input is built straight off the group + precomputed context."""
    mi = _mention_scoring_input(_group(from_structured=True), name_df=5, selector_files={"a@b.com": frozenset()})
    assert mi.name == "Greg Wexley"
    assert mi.normalized_name == "greg wexley"
    assert mi.entity_type is EntityType.PERSON
    assert mi.provenance == "email_header"
    assert mi.selector_values == frozenset({"a@b.com"})
    assert mi.name_df == 5


def test_plan_auto_when_top_band_auto():
    """A top AUTO candidate -> the sweep attaches the group now."""
    assert _plan(_group(), [_sc(0.95, ResolutionBand.AUTO)], CFG) == "auto"


def test_plan_review_when_any_review_band():
    """No auto, but a review-worthy candidate -> file it for the queue."""
    assert _plan(_group(), [_sc(0.7, ResolutionBand.REVIEW)], CFG) == "review"


def test_plan_provisional_for_trustworthy_typed_group():
    """Nothing surfaced, but a typed group with enough mentions -> provisional entity."""
    assert _plan(_group(mention_ids=["m1", "m2", "m3"]), [_sc(0.2, None)], CFG) == "provisional"


def test_plan_left_for_untyped_group_with_no_candidate():
    """An untyped email-header name with no match is left for an analyst."""
    g = _group(entity_type=None, from_structured=True, mention_ids=["m1"])
    assert _plan(g, [], CFG) == "left"


def test_plan_left_when_thin_and_no_candidate():
    """A one-off prose name with no candidate and below the min-mentions floor is left."""
    assert _plan(_group(mention_ids=["m1"], from_structured=False), [], CFG) == "left"


def test_plan_ignores_vetoed_candidates():
    """A vetoed top candidate never drives an auto/review plan."""
    g = _group(mention_ids=["m1"], from_structured=False)
    assert _plan(g, [_sc(0.99, ResolutionBand.AUTO, vetoed=True)], CFG) == "left"


def test_plan_respects_no_create():
    """--no-create (create_provisional=False) turns a would-be provisional into left."""
    cfg = CFG.model_copy(update={"create_provisional": False})
    assert _plan(_group(), [_sc(0.2, None)], cfg) == "left"


def test_one_type_per_name():
    """A verified type wins; legal forms and known given names decide; else NER must lean 2:1."""
    given = frozenset({"yoshua", "kevin", "greg"})

    def decide(key: str, p: int, o: int, v: EntityType | None = None) -> EntityType | None:
        return _decide_name_type(key, person=p, organization=o, settled=v, given_names=given)

    assert decide("yoshua bengio", 1, 3) == EntityType.PERSON
    assert decide("kevin oduya", 1, 1) == EntityType.PERSON
    assert decide("acme inc", 5, 1) == EntityType.ORGANIZATION
    assert decide("pixel academy", 1, 2) == EntityType.ORGANIZATION
    assert decide("harris", 2, 2) is None
    assert decide("harris", 2, 2, EntityType.PERSON) == EntityType.PERSON
    assert decide("greg wexley", 0, 0) is None
    # a given name only says person when NER said so at least once
    assert decide("kevin university", 0, 160) == EntityType.ORGANIZATION
    # the key drops the legal form; a spelling keeps it
    assert (
        _decide_name_type(
            "quillfield airways",
            person=3,
            organization=1,
            settled=None,
            given_names=given,
            spellings=["Quillfield Airways", "Quillfield Airways, Inc"],
        )
        == EntityType.ORGANIZATION
    )
    # a legal form loses to overwhelming person tags: a stray `Wexley Inc`, or `/Corp/` in every spelling
    assert decide("ida wexley inc", 8000, 4) == EntityType.PERSON
    assert decide("ida wexley corp acme", 500, 0) == EntityType.PERSON
    assert decide("ida wexley inc", 8000, 4, EntityType.ORGANIZATION) == EntityType.ORGANIZATION
    group = _group(normalized_value="harris", mention_ids=["m"] * 50, type_undecided=True)
    assert not _can_create(group, CFG)


def test_given_names_learned_from_person_tags_only():
    """An untyped sender name (`Varnley Outlet`) or an org-tagged one never teaches a given name."""
    tags = [
        _NameTags("greg wexley", ["Greg Wexley"], 5, 0),
        _NameTags("varnley outlet", ["Varnley Outlet"], 0, 0),
        _NameTags("osgrove university", ["Osgrove University"], 1, 90),
    ]
    assert _person_spellings(tags) == ["Greg Wexley"]
    assert _name_words(_person_spellings(tags)).given == frozenset({"greg"})


def test_function_words_are_not_names():
    assert not _is_meaningful_name("the")
    assert not _is_meaningful_name("of the")
    assert _is_meaningful_name("the hague")
    assert _is_meaningful_name("will")
