from cipher.orchestration.org_structure import (
    Organization,
    same_organization_groups,
    same_organization_rule,
    suggest_parents,
)


def _org(name: str, *, mentions: int = 20, domains: frozenset[str] = frozenset()) -> Organization:
    return Organization(id=name, name=name, words=tuple(name.split(" ")), mentions=mentions, domains=set(domains))


def _pairs(*organizations: Organization) -> set[tuple[str, str]]:
    return {(unit.id, parent.id) for unit, parent, _, is_same in suggest_parents(list(organizations)) if not is_same}


def _same(*organizations: Organization) -> set[tuple[str, str]]:
    return {(unit.id, parent.id) for unit, parent, _, is_same in suggest_parents(list(organizations)) if is_same}


def test_units_go_under_the_longest_parent_name_and_an_institution_without_its_word():
    pairs = _pairs(
        _org("tallowmere university"),
        _org("tallowmere athletics"),
        _org("tallowmere university mens soccer"),
        _org("wexley europe"),
        _org("wexley europe research"),
        _org("wexley"),
    )
    assert pairs == {
        ("tallowmere athletics", "tallowmere university"),
        ("tallowmere university mens soccer", "tallowmere university"),
        ("wexley europe", "wexley"),
        ("wexley europe research", "wexley europe"),
    }


def test_the_same_organization_again_is_a_merge_and_generic_words_are_nothing():
    places = {"new jersey", "philadelphia"}
    organizations = [
        _org("tallowmere university"),
        _org("tallowmere university of new jersey"),
        _org("tallowmere u"),
        _org("american"),
        _org("american wexley holdings"),
        _org("wexley bank"),
        _org("wexley bank of philadelphia"),
        _org("department"),
        _org("department of wexley affairs"),
        _org("wexley of"),
        _org("tallowmere fc"),
        _org("wexley holdings"),
        _org("wexley holdings ai"),
    ]
    found = suggest_parents(organizations, is_place=lambda words: words in places)
    assert {(u.id, p.id) for u, p, _, same in found if same} == {
        ("tallowmere university of new jersey", "tallowmere university"),
        ("tallowmere u", "tallowmere university"),
    }
    assert {(u.id, p.id) for u, p, _, same in found if not same} == {
        ("wexley bank of philadelphia", "wexley bank"),
    }


def test_another_institution_word_is_another_institution():
    assert not suggest_parents([_org("tallowmere university"), _org("tallowmere college")])


def test_names_that_merely_start_the_same_way_are_not_units():
    assert not _pairs(
        _org("business"),
        _org("business insider"),
        _org("university of"),
        _org("university of tallowmere"),
        _org("wexley"),
        _org("wexley brain"),
    )


def test_a_rarely_named_one_word_parent_or_a_region_is_not_a_parent():
    assert not _pairs(_org("insurance", mentions=5), _org("insurance department"))
    regions = {"tallowmere"}
    found = suggest_parents([_org("tallowmere"), _org("tallowmere research")], is_region=lambda name: name in regions)
    assert not found


def test_a_shared_domain_picks_between_two_parents():
    pairs = _pairs(
        _org("tallowmere college", domains=frozenset({"tallowmere.edu"})),
        _org("tallowmere bank"),
        _org("tallowmere rowing", domains=frozenset({"tallowmere.edu"})),
    )
    assert pairs == {("tallowmere rowing", "tallowmere college")}


def _w(name: str) -> tuple[str, ...]:
    return tuple(name.split(" "))


def test_names_an_analyst_merges_on_sight():
    institutions = {_w("tallowmere university")}
    rule = lambda a, b: same_organization_rule(_w(a), _w(b), institutions=institutions)  # noqa: E731
    assert rule("tallowmere u", "tallowmere university")
    assert rule("tallowmere university mens soccer", "tallowmere mens soccer")
    assert rule("tallowmeres mens soccer", "tallowmere mens soccer")
    assert not rule("tallowmere university soccer", "tallowmere mens soccer")
    assert not rule("tallowmere c", "tallowmere university")
    assert not rule("nike academy", "nike")
    assert not same_organization_rule(_w("wexley u"), _w("wexley university"), institutions=set())


def test_same_organization_groups_fold_every_spelling_unless_kept_apart():
    orgs = [
        _org("tallowmere university"),
        _org("tallowmere u"),
        _org("tallowmere mens soccer"),
        _org("tallowmere university mens soccer"),
        _org("tallowmeres mens soccer"),
        _org("tallowmere university soccer"),
    ]
    groups = sorted(sorted(o.name for o in members) for members, _ in same_organization_groups(orgs, rejected=set()))
    assert groups == [
        ["tallowmere mens soccer", "tallowmere university mens soccer", "tallowmeres mens soccer"],
        ["tallowmere u", "tallowmere university"],
    ]
    ids = {o.name: o.id for o in orgs}
    kept_apart = {frozenset((ids["tallowmere u"], ids["tallowmere university"]))}
    assert len(same_organization_groups(orgs, rejected=kept_apart)) == 1


def test_a_place_in_brackets_after_the_full_name_is_the_same_organization():
    orgs = [_org("tallowmere university"), _org("tallowmere university nj")]
    orgs[1].name = "Tallowmere University (NJ)"
    places = {"NJ"}
    groups = same_organization_groups(orgs, rejected=set(), is_place=lambda text: text in places)
    assert [sorted(o.words for o in members) for members, _ in groups] == [
        [("tallowmere", "university"), ("tallowmere", "university", "nj")]
    ]
    orgs[1].name = "Tallowmere University NJ"
    assert not same_organization_groups(orgs, rejected=set(), is_place=lambda text: text in places)


def test_a_bare_word_is_the_one_organization_named_after_it():
    from collections import Counter

    from cipher.orchestration.org_structure import short_name_owners

    tallowmere = Organization(id="u", name="Tallowmere University", words=("tallowmere", "university"))
    athletics = Organization(id="a", name="Tallowmere Athletics", words=("tallowmere", "athletics"))
    tagged = {"tallowmere": Counter({"ORGANIZATION": 4, "PERSON": 3}), "quillfeather": Counter({"PERSON": 5})}
    owners = short_name_owners(tagged, [tallowmere, athletics], person_words=set(), parent_of={"a": "u"})
    assert owners == {"tallowmere": tallowmere}
    assert not short_name_owners(tagged, [tallowmere, athletics], person_words=set())
    assert not short_name_owners(tagged, [tallowmere], person_words={"tallowmere"})
