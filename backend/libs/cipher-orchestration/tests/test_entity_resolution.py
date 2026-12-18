"""Pure-logic tests for the Fellegi-Sunter resolution scorer (no DB)."""

from cipher.orchestration.entity_resolution import (
    CandidateScoringInput,
    MentionScoringInput,
    build_explanation,
    decide,
    score_candidate,
)
from cipher.schemas.graph.entity_match import EntityMatchMethod
from cipher.schemas.graph.entity_resolution import DEFAULT_RESOLUTION_CONFIG, FeatureLevel, ResolutionBand
from cipher.schemas.graph.ontology import EntityType

CFG = DEFAULT_RESOLUTION_CONFIG


def _mention(name, **kw):
    kw.setdefault("normalized_name", name.lower())
    kw.setdefault("entity_type", EntityType.PERSON)
    kw.setdefault("provenance", "text")
    return MentionScoringInput(name=name, **kw)


def _candidate(name, **kw):
    kw.setdefault("entity_type", EntityType.PERSON)
    kw.setdefault("entity_id", "e1")
    return CandidateScoringInput(display_name=name, **kw)


def test_selector_plus_exact_name_on_header_is_auto():
    """Shared email + exact name from an email header -> AUTO via the selector rule."""
    m = _mention("Greg Wexley", provenance="email_header", selector_values=frozenset({"gwexley@gmail.com"}))
    c = _candidate(
        "Gregory Wexley", selector_values=frozenset({"gwexley@gmail.com"}), blocked_by=("selector", "name_exact")
    )
    # name_exact needs an exact fold; use the same surface for the exact-name feature.
    c2 = _candidate("Greg Wexley", selector_values=frozenset({"gwexley@gmail.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c2, CFG)
    decide([sc], CFG)
    assert sc.band is ResolutionBand.AUTO
    assert sc.match_method is EntityMatchMethod.SELECTOR_BLOCKING
    assert not sc.vetoed
    # the weaker candidate (name differs) still scores high on the selector alone
    assert score_candidate(m, c, CFG).score > 0.9


def test_exact_name_text_only_is_review_not_auto():
    """An exact name match with no selector is high-scoring but never auto."""
    m = _mention("Jonathan Archer")
    c = _candidate("Jonathan Archer", blocked_by=("name_exact", "key:folded"))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert sc.score > CFG.auto_threshold
    assert sc.band is ResolutionBand.REVIEW  # auto_methods == ['selector'] only


def test_different_surname_and_given_is_vetoed():
    """name_structure CONFLICT zeroes the score regardless of anything else."""
    m = _mention("Greg Wexley")
    c = _candidate("Sarah Whitfield")
    sc = score_candidate(m, c, CFG)
    assert sc.vetoed and sc.score == 0.0
    decide([sc], CFG)
    assert sc.band is None


def test_person_vs_organization_is_vetoed():
    """type_agreement CONFLICT vetoes even a strong name match."""
    m = _mention("Globex", entity_type=EntityType.PERSON)
    c = _candidate("Globex", entity_type=EntityType.ORGANIZATION)
    sc = score_candidate(m, c, CFG)
    assert sc.vetoed


def test_dob_conflict_vetoes_exact_name():
    """A contradicting date of birth beats an exact name."""
    m = _mention("John Smith", attributes={"date_of_birth": "1980-01-01"})
    c = _candidate("John Smith", attributes={"date_of_birth": "1975-06-30"})
    sc = score_candidate(m, c, CFG)
    assert sc.vetoed


def test_same_surname_different_given_is_vetoed():
    """Two fully-spelled, unrelated first names under one surname = a different person."""
    m = _mention("Greg Wexley")
    c = _candidate("Priya Wexley", trigram_score=0.6)
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert sc.vetoed
    assert sc.score == 0.0
    assert sc.band is None
    assert any(f.name == "name_structure" and f.level is FeatureLevel.CONFLICT for f in sc.features)


def test_alias_with_another_given_name_does_not_veto_when_one_name_agrees():
    """An alias by middle name (`Theodore Wexley` for Greg Theodore Wexley) must not veto `Greg Wexley`."""
    m = _mention("Greg Wexley")
    c = _candidate("Gregory T. Wexley", aliases=("Theodore Wexley",), trigram_score=0.6)
    assert not score_candidate(m, c, CFG).vetoed
    assert score_candidate(_mention("Priya Wexley"), c, CFG).vetoed


def test_given_name_cut_short_is_review_not_veto():
    """`Theo Wexley` / `Theodore Wexley`: one given name starts the other -- reviewable, not a different person."""
    sc = score_candidate(_mention("Theo Wexley"), _candidate("Theodore Wexley", trigram_score=0.6), CFG)
    assert not sc.vetoed
    assert any(f.name == "name_structure" and f.level is FeatureLevel.MODERATE for f in sc.features)


def test_cross_script_translit_reaches_review():
    """A Cyrillic mention resolving to its romanized entity is at least review-worthy."""
    m = _mention("Иван Петров", culture="east_slavic")
    c = _candidate("Ivan Petrov", blocked_by=("key:translit",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert sc.band is ResolutionBand.REVIEW
    assert any(f.name == "name_translit" and f.level is FeatureLevel.EXACT for f in sc.features)


def test_term_frequency_downweights_common_names():
    """An exact match on a name shared by many entities scores lower."""
    c = _candidate("John Smith")
    rare = score_candidate(_mention("John Smith", name_df=1), c, CFG).score
    common = score_candidate(_mention("John Smith", name_df=40), c, CFG).score
    assert common < rare


def test_conflicting_name_overrides_shared_mailbox():
    """A shared family mailbox does not rescue a candidate whose first name conflicts."""
    m = _mention("Ruth Wexley", provenance="email_header", selector_values=frozenset({"wexley213@yahoo.com"}))
    c = _candidate("Theodore Wexley", selector_values=frozenset({"wexley213@yahoo.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert sc.vetoed
    assert sc.band is None


def test_shared_mailbox_bare_surname_is_review_not_auto():
    """A surname-only mention on a shared address: high score from the selector, but held."""
    m = _mention("Wexley", provenance="email_header", selector_values=frozenset({"wexley213@yahoo.com"}))
    c = _candidate("Theodore Wexley", selector_values=frozenset({"wexley213@yahoo.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert not sc.vetoed
    assert sc.score == CFG.no_name_evidence_cap  # a shared address with no name evidence is capped
    assert sc.band is ResolutionBand.REVIEW  # but no first name to agree on -> held


def test_shared_identifier_names_the_files_it_came_from():
    """The shared-identifier signal says how often the name sits next to the address, and in which emails."""
    address = "wexley213@yahoo.com"
    m = _mention(
        "Marta Quillon",
        provenance="email_header",
        selector_values=frozenset({address}),
        selector_files={address: frozenset({"file-b", "file-a"})},
    )
    c = _candidate("Theodore Wexley", selector_values=frozenset({address}), blocked_by=("selector",))
    shared = next(f for f in score_candidate(m, c, CFG).features if f.name == "selector_overlap")
    assert shared.file_ids == ["file-a", "file-b"]
    assert shared.detail == f"shared {address} -- next to this name in 2 email headers"


def _on_address(name, headers_with, headers_elsewhere=0, address="wexley213@yahoo.com"):
    """A name seen next to `address` in `headers_with` email headers and next to other addresses in the rest."""
    files = {address: frozenset(f"with-{i}" for i in range(headers_with))}
    if headers_elsewhere:
        files["marta.q@example.com"] = frozenset(f"elsewhere-{i}" for i in range(headers_elsewhere))
    return _mention(name, provenance="email_header", selector_values=frozenset(files), selector_files=files)


def _theodore():
    return _candidate(
        "Theodore Wexley",
        aliases=("Theo",),
        selector_values=frozenset({"wexley213@yahoo.com"}),
        blocked_by=("selector",),
    )


def test_different_name_used_with_the_address_is_a_possible_alias():
    """A burner name used again and again from someone's address comes up for review, never auto."""
    sc = score_candidate(_on_address("Marta Quillon", headers_with=4, headers_elsewhere=1), _theodore(), CFG)
    decide([sc], CFG)
    structure = next(f for f in sc.features if f.name == "name_structure")
    assert not sc.vetoed
    assert structure.level is FeatureLevel.CONFLICT and structure.contribution == 0
    assert "4 of 5 email headers" in (structure.detail or "")
    assert len(structure.file_ids) == 4
    assert sc.score == CFG.no_name_evidence_cap
    assert sc.band is ResolutionBand.REVIEW


def test_one_off_pairing_with_a_different_name_is_vetoed():
    """Spam addressed to the wrong name: once next to the address, mostly elsewhere -- and `Theo` doesn't rescue it."""
    sc = score_candidate(_on_address("Marta Quillon", headers_with=1, headers_elsewhere=9), _theodore(), CFG)
    assert sc.vetoed


def test_relative_on_a_family_mailbox_stays_vetoed_however_often():
    sc = score_candidate(_on_address("Ruth Wexley", headers_with=6), _theodore(), CFG)
    assert sc.vetoed


def test_shared_mailbox_with_real_name_match_still_autos():
    """Same address + an actual name match -> auto (the family-mailbox guard doesn't over-block)."""
    m = _mention("Priya Wexley", provenance="email_header", selector_values=frozenset({"wexley213@yahoo.com"}))
    c = _candidate("Priya Wexley", selector_values=frozenset({"wexley213@yahoo.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert sc.band is ResolutionBand.AUTO


def test_name_agreement_guard_can_be_disabled():
    """Lifting the name guard and the no-name-evidence cap restores selector-only auto."""
    cfg = CFG.model_copy(update={"require_name_agreement_for_auto": False, "no_name_evidence_cap": 1.0})
    m = _mention("Wexley", provenance="email_header", selector_values=frozenset({"x@y.com"}))
    c = _candidate("Theodore Wexley", selector_values=frozenset({"x@y.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, cfg)
    decide([sc], cfg)
    assert sc.band is ResolutionBand.AUTO


def test_given_name_initial_surname_ranks_above_conflict():
    """'Greg Wexley' vs 'Greg W' (given exact, surname initial) beats 'Theodore Wexley' (vetoed)."""
    m = _mention("Greg Wexley", provenance="email_header", selector_values=frozenset({"wexley213@yahoo.com"}))
    right = _candidate(
        "Greg W", entity_id="greg-b", selector_values=frozenset({"wexley213@yahoo.com"}), blocked_by=("selector",)
    )
    wrong = _candidate(
        "Theodore Wexley", entity_id="ed", selector_values=frozenset({"wexley213@yahoo.com"}), blocked_by=("selector",)
    )
    scored = [score_candidate(m, right, CFG), score_candidate(m, wrong, CFG)]
    decide(scored, CFG)
    by_id = {s.entity_id: s for s in scored}
    assert not by_id["greg-b"].vetoed
    assert by_id["ed"].vetoed
    assert by_id["greg-b"].score > by_id["ed"].score


def test_decide_margin_blocks_ambiguous_auto():
    """Two near-tied top candidates: neither auto-resolves."""
    m = _mention("A B", provenance="email_header", selector_values=frozenset({"x@y.com"}))
    c1 = _candidate("A B", entity_id="e1", selector_values=frozenset({"x@y.com"}), blocked_by=("selector",))
    c2 = _candidate("A B", entity_id="e2", selector_values=frozenset({"x@y.com"}), blocked_by=("selector",))
    scored = [score_candidate(m, c1, CFG), score_candidate(m, c2, CFG)]
    decide(scored, CFG)
    assert all(s.band is not ResolutionBand.AUTO for s in scored)


def test_build_explanation_shape():
    """The stored explanation carries the non-empty features and the band."""
    m = _mention("Greg Wexley", provenance="email_header", selector_values=frozenset({"gw@x.com"}))
    c = _candidate("Greg Wexley", selector_values=frozenset({"gw@x.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    exp = build_explanation(sc, candidates_considered=1, runner_up_score=None, config=CFG)
    assert exp.band is sc.band
    assert exp.blocking == ["selector"]
    assert all(f.level is not FeatureLevel.NONE for f in exp.features)
    assert any(f.name == "selector_overlap" for f in exp.features)


def test_no_name_evidence_is_capped_but_still_suggested():
    """'friend <gwexley04@...>' shares Greg's address but says nothing about his name: a weak suggestion."""
    m = _mention("friend", provenance="email_header", selector_values=frozenset({"gwexley04@gmail.com"}))
    c = _candidate("Greg W", selector_values=frozenset({"gwexley04@gmail.com"}), blocked_by=("selector",))
    sc = score_candidate(m, c, CFG)
    decide([sc], CFG)
    assert not sc.vetoed
    assert sc.score == CFG.no_name_evidence_cap
    assert sc.band is ResolutionBand.REVIEW


def test_same_place_of_birth_supports_a_match_and_a_different_one_does_not_count_against():
    """A city on one record and a state on another can both be right, so only agreement counts."""
    from cipher.orchestration.entity_resolution import _f_attribute_agreement

    m = _mention("Thomas Wexley", attributes={"place_of_birth": "Zenith City"})
    assert _f_attribute_agreement(m, _candidate("Thomas Wexley", attributes={"place_of_birth": "ZENITH CITY"})) == (
        FeatureLevel.MODERATE,
        "place of birth Zenith City",
    )
    assert _f_attribute_agreement(m, _candidate("Thomas Wexley", attributes={"place_of_birth": "Utopia"}))[0] == (
        FeatureLevel.NONE
    )


def test_merge_rule_takes_evidence_from_features_and_respects_a_veto():
    """Other evidence is a strong address/selector/attribute/face feature; a vetoed pair never merges."""
    from cipher.orchestration.entity_resolution import ScoredCandidate, merge_rule
    from cipher.schemas.graph.entity_match import EntityMatchMethod
    from cipher.schemas.graph.entity_resolution import FeatureLevel, ResolutionFeature
    from cipher.schemas.graph.ontology import EntityType

    def sc(*features: tuple[str, FeatureLevel], vetoed: bool = False) -> ScoredCandidate:
        return ScoredCandidate(
            entity_id="e",
            score=0.99,
            vetoed=vetoed,
            features=[ResolutionFeature(name=n, level=lv, weight=1.0, contribution=1.0) for n, lv in features],
            match_method=EntityMatchMethod.NAME_STRUCTURE,
            blocked_by=("trigram",),
        )

    person = EntityType.PERSON
    assert merge_rule("Greg T Wexley", "Greg Wexley", entity_type=person, sc=sc(("address_name", FeatureLevel.STRONG)))
    assert (
        merge_rule("Greg T Wexley", "Greg Wexley", entity_type=person, sc=sc(("address_name", FeatureLevel.WEAK)))
        is None
    )
    assert (
        merge_rule("Greg T Wexley", "Greg Wexley", entity_type=person, sc=sc(("name_trigram", FeatureLevel.STRONG)))
        is None
    )
    assert merge_rule("Zoë Wexley", "Zoe Wexley", entity_type=person, sc=sc(vetoed=True)) is None


def test_faces_that_look_alike_support_a_match_and_unlike_faces_never_count_against():
    from cipher.orchestration.entity_resolution import (
        CandidateScoringInput,
        MentionScoringInput,
        score_candidate,
    )
    from cipher.schemas.graph.entity_resolution import EntityResolutionConfig, FeatureLevel
    from cipher.schemas.graph.ontology import EntityType

    config = EntityResolutionConfig()
    mention = MentionScoringInput(
        name="Thomas Quincy Wexley",
        normalized_name="thomas quincy wexley",
        entity_type=EntityType.PERSON,
        provenance="text",
    )

    def score(similarity: float | None):
        candidate = CandidateScoringInput(
            entity_id="e",
            entity_type=EntityType.PERSON,
            display_name="Thomas Q Wexley",
            face_similarity=similarity,
            blocked_by=("trigram",),
        )
        result = score_candidate(mention, candidate, config)
        return result.score, next(f.level for f in result.features if f.name == "face_similarity")

    no_faces, level = score(None)
    assert level == FeatureLevel.NONE
    alike, level = score(0.57)
    assert level == FeatureLevel.MODERATE and alike > no_faces
    same, level = score(0.7)
    assert level == FeatureLevel.STRONG and same > alike
    unlike, level = score(0.1)
    assert level == FeatureLevel.NONE and unlike == no_faces


def test_a_shared_home_address_supports_a_match_more_when_both_links_are_settled():
    from cipher.orchestration.entity_resolution import CandidateScoringInput, MentionScoringInput, score_candidate
    from cipher.schemas.graph.entity_resolution import EntityResolutionConfig, FeatureLevel
    from cipher.schemas.graph.ontology import EntityType

    def level(own: dict[str, bool], other: dict[str, bool]) -> FeatureLevel:
        mention = MentionScoringInput(
            name="Thomas Quincy Wexley",
            normalized_name="thomas quincy wexley",
            entity_type=EntityType.PERSON,
            provenance="text",
            addresses=own,
        )
        candidate = CandidateScoringInput(
            entity_id="e", entity_type=EntityType.PERSON, display_name="Thomas Q Wexley", addresses=other
        )
        result = score_candidate(mention, candidate, EntityResolutionConfig())
        return next(f.level for f in result.features if f.name == "shared_address")

    assert level({"home": True}, {"home": True}) == FeatureLevel.STRONG
    assert level({"home": True}, {"home": False}) == FeatureLevel.MODERATE
    assert level({"home": True}, {"elsewhere": True}) == FeatureLevel.NONE
