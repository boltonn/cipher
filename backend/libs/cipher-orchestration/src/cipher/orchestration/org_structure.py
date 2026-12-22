"""Organization structure: "Rowan Athletics" is probably a unit of "Rowan University".

Suggests `sub_org_of` edges for an analyst to confirm; it never adds an edge itself. The rule:

1. **The name starts with another organization's name.** The parent is the organization whose name
   key is the longest whole-word prefix of the unit's ("Wexley Europe Research" goes under "Wexley
   Europe", not "Wexley"). An institution name also offers its name without the institution word, so
   "Rowan Athletics" finds "Rowan University" through "Rowan".
2. **What follows must look like a unit**: a unit word (department, research, athletics, soccer, Europe), a
   place, or the two share a web domain; otherwise nothing is suggested ("Business Insider" is not a unit of
   "Business"). A parent name ending in "of" or "for" is an extraction fragment and never a parent. A tail that only qualifies the same organization ("... of
   New Jersey", a lone letter, another institution word) makes it the same organization: an auto-created
   one gets a merge proposal into the parent ("Rowan U" -> Rowan University), shown as a possible
   duplicate on both pages.
3. **Shared web domains** (`has_selector` email addresses and domains) raise the confidence, stand in for a
   unit word, and break ties between parents with an equally long name.

Before suggesting, names an analyst would merge on sight are merged (`same_organization_rule`), the rule
recorded so **Unmerge name group** undoes it: an abbreviated institution word ("Rowan U" = Rowan
University), a state or country in brackets ("Rowan University (NJ)") and a sub-organization written with or without its parent's institution word or a possessive ("Rowan
University Men's Soccer Team" = "Rowans Men's Soccer" = "Rowan Mens Soccer").

A prefix that is one generic word ("American", "National") never counts, a one-word parent needs
`MIN_ONE_WORD_PARENT_MENTIONS` mentions (or a shared domain), and a country or state written as an
organization ("Delaware") is never a parent. Units with a confirmed
parent, and pairs that would make a cycle, are skipped. Re-runnable: the candidate triple constraint
drops repeats, including pairs a reviewer already rejected.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from loguru import logger
from pyselectors.domains import registrable_domain
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.entity_match import PostgresEntityMatchRepository
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.utils import normalize_name, row_batches
from cipher.places.gazetteer import Gazetteer, PlaceKind
from cipher.schemas.graph.entity_match import EntityMatchCreate, EntityMatchMethod
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.entity_resolution import ResolutionBand, ResolutionExplanation
from cipher.schemas.graph.ontology import RelationshipType
from cipher.schemas.graph.resolution_feature import FeatureLevel, ResolutionFeature

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

INSTITUTION_WORDS = frozenset(
    {"university", "college", "school", "academy", "institute", "company", "group", "bank", "hospital", "foundation"}
)
# words that start many unrelated names, never a parent on their own
GENERIC_WORDS = frozenset(
    {"american", "national", "united", "first", "new", "general", "global", "international", "north", "south"}
    | {"east", "west", "central", "city", "state", "us", "usa", "world", "the", "my", "your"}
    | {"university", "center", "club", "union", "reserve", "goal", "star", "author", "fire", "black", "force"}
    | {"little", "management", "government", "community", "enterprise", "girls", "boys", "theater", "metro"}
    | {"insight", "better", "real", "total", "life", "social", "vision", "future", "program", "health", "cloud"}
    | {"department", "science", "federal", "artificial", "machine", "data", "service", "services", "soccer"}
    | {"energy", "premier", "academy", "sports", "media", "news", "digital", "tech", "technology"}
)
# a one-word parent needs this much use of its own name (or a shared domain): fewer is usually a common
# noun extraction kept ("Insurance", "Field")
MIN_ONE_WORD_PARENT_MENTIONS = 10
# "<one of these> of <place>" is the same institution named with its place
_CAMPUS_WORDS = frozenset({"university", "college", "school"})
# a tail starting with these names something other than a unit, unless it is "of <place>"
_SAME_ORG_TAIL_STARTS = frozenset({"of", "in", "at", "de", "du", "la", "the", "and", "&"})
# a parent name ending in one is an extraction fragment ("University of", "Department of")
_FUNCTION_WORDS = frozenset({"of", "for", "the", "and", "&", "de", "in", "at", "on", "to", "a"})
# words that make the rest of a name a unit: a function, a department, a team or a line of business
UNIT_WORDS = frozenset(
    {"division", "services", "service", "office", "offices", "branch", "labs", "lab", "research", "department"}
    | {"team", "center", "centre", "institute", "school", "college", "library", "libraries", "admissions"}
    | {"athletics", "sports", "soccer", "football", "basketball", "baseball", "softball", "lacrosse", "hockey"}
    | {"rugby", "volleyball", "tennis", "swimming", "track", "rowing", "golf", "wrestling", "club", "band"}
    | {"operations", "engineering", "marketing", "sales", "support", "recruiting", "finance", "legal", "security"}
    | {"studios", "studio", "entertainment", "media", "pictures", "records", "publishing", "press", "news"}
    | {"ventures", "capital", "health", "healthcare", "hospital", "clinic", "foundation", "fund", "trust"}
    | {"europe", "asia", "americas", "africa", "international", "global", "online", "digital", "cloud"}
    | {"bookstore", "housing", "parking", "alumni", "police", "store", "shop", "outlet", "card", "bank"}
)
NAME_CONFIDENCE = 0.7
SAME_ORGANIZATION_SCORE = 0.75
DOMAIN_BONUS = 0.15

_ORGANIZATIONS = text(
    """
    SELECT e.id, e.display_name, e.display_name_normalized AS key, e.is_provisional, e.is_verified,
           (SELECT count(*) FROM mention m WHERE m.entity_id = e.id) AS mentions
    FROM entity e
    WHERE e.entity_type = 'ORGANIZATION' AND e.dataset_ids @> ARRAY[CAST(:dataset_id AS text)]
      AND e.display_name_normalized IS NOT NULL
    """
)
_SELECTORS = text(
    """
    SELECT r.src_entity_id, s.display_name FROM entity_relationship r
    JOIN entity o ON o.id = r.src_entity_id AND o.entity_type = 'ORGANIZATION'
    JOIN entity s ON s.id = r.dst_entity_id AND s.entity_type = 'SELECTOR'
    WHERE r.relationship_type = 'HAS_SELECTOR' AND o.dataset_ids @> ARRAY[CAST(:dataset_id AS text)]
    """
)
_REJECTED = text(
    "SELECT provisional_entity_id, normalized_value, entity_id FROM entity_match "
    "WHERE status = 'REJECTED' AND dataset_id = :dataset_id"
)
_NAME_KEYS = text(
    "SELECT DISTINCT normalized_value FROM mention "
    "WHERE entity_id = :entity_id AND entity_attribute = 'name' AND normalized_value IS NOT NULL"
)
# unresolved one-word names, with how the recognizer tagged their mentions
_SHORT_NAMES = text(
    """
    SELECT m.normalized_value AS word, m.entity_type, count(*) AS n
    FROM mention m
    WHERE m.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND m.entity_id IS NULL AND m.entity_attribute = 'name'
      AND m.normalized_value IS NOT NULL AND position(' ' IN m.normalized_value) = 0
      AND m.entity_type IN ('PERSON', 'ORGANIZATION', 'LOCATION')
      AND NOT EXISTS (SELECT 1 FROM name_group g WHERE g.dataset_id = :dataset_id
                      AND g.normalized_value = m.normalized_value AND g.is_ambiguous)
    GROUP BY 1, 2
    """
)
# words in the names of people an analyst verified (a bare word one of them carries may be that person)
_VERIFIED_PERSON_WORDS = text(
    """
    SELECT DISTINCT w FROM entity e CROSS JOIN unnest(string_to_array(e.display_name_normalized, ' ')) AS w
    WHERE e.entity_type = 'PERSON' AND e.is_verified AND e.dataset_ids @> ARRAY[CAST(:dataset_id AS text)]
    """
)
_PARENTS = text("SELECT src_entity_id, dst_entity_id FROM entity_relationship WHERE relationship_type = 'SUB_ORG_OF'")


@dataclass
class Organization:
    id: str
    name: str
    words: tuple[str, ...]
    mentions: int = 0
    domains: set[str] = field(default_factory=set)
    is_verified: bool = False


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _without_parent_word(words: tuple[str, ...], institutions: set[tuple[str, ...]]) -> tuple[str, ...]:
    """Drop an institution word that ends a known institution's name (`rowan university mens` -> `rowan mens`)."""
    return tuple(
        w
        for i, w in enumerate(words)
        if not (0 < i < len(words) - 1 and w in INSTITUTION_WORDS and words[: i + 1] in institutions)
    )


def same_organization_rule(
    words: tuple[str, ...],
    other: tuple[str, ...],
    *,
    institutions: set[tuple[str, ...]],
    bracketed_place: Callable[[tuple[str, ...], tuple[str, ...]], bool] = lambda _name, _tail: False,
) -> str | None:
    """Why two organization name keys are one organization without review, else None.

    - an institution word cut to its initial (`rowan u` / `rowan university`);
    - a unit's name with or without its parent institution's word, or with a plural or possessive `s`
      (`rowan university mens soccer` / `rowans mens soccer` / `rowan mens soccer`), when `rowan university`
      is itself an organization and the name holds a unit word.

    Never a bare institution word added (`nike academy` / `nike`) or a different unit (`rowan university
    soccer` / `rowan mens soccer`). `institutions` is every organization key ending in an institution word.
    - a state or country in brackets after the other's full name (`Rowan University (NJ)` / `rowan university`):
      `bracketed_place(longer key, tail)` says the tail was bracketed and names a place.
    """
    if words == other or min(len(words), len(other)) < 2:
        return None
    shorter, longer = sorted((words, other), key=len)
    if longer[: len(shorter)] == shorter and bracketed_place(longer, longer[len(shorter) :]):
        return "place in brackets after the name"
    short, long = sorted((words, other), key=lambda w: len(w[-1]))
    if (
        len(short) == len(long)
        and short[:-1] == long[:-1]
        and len(short[-1]) == 1
        and long[-1] in INSTITUTION_WORDS
        and long[-1].startswith(short[-1])
        and long in institutions
        and not set(short[:-1]) <= GENERIC_WORDS
    ):
        return "institution word abbreviated"
    core = tuple(_singular(w) for w in _without_parent_word(words, institutions))
    other_core = tuple(_singular(w) for w in _without_parent_word(other, institutions))
    if core == other_core and len(core) >= 2 and set(core) & UNIT_WORDS and not set(core) <= GENERIC_WORDS:
        return "same unit, with or without its parent's institution word or a possessive"
    return None


def same_organization_groups(
    organizations: list["Organization"],
    *,
    rejected: set[frozenset[str]],
    is_place: Callable[[str], bool] = lambda _text: False,
) -> list[tuple[list["Organization"], dict[str, str]]]:
    """Organizations `same_organization_rule` makes one, grouped: (members, {member id: rule})."""
    institutions = {o.words for o in organizations if o.words[-1] in INSTITUTION_WORDS}
    name_of = {o.words: o.name for o in organizations}

    def bracketed_place(key: tuple[str, ...], tail: tuple[str, ...]) -> bool:
        inside = name_of.get(key, "").rpartition("(")[2].rstrip(") ")
        return bool(inside) and normalize_name(inside) == " ".join(tail) and is_place(inside)

    by_first: dict[str, list[Organization]] = defaultdict(list)
    for organization in organizations:
        by_first[_singular(organization.words[0])].append(organization)
    parent: dict[str, str] = {}
    rule_of: dict[str, str] = {}

    def root(node: str) -> str:
        while parent.get(node, node) != node:
            node = parent[node]
        return node

    for bucket in by_first.values():
        for i, a in enumerate(bucket):
            for b in bucket[i + 1 :]:
                if frozenset((a.id, b.id)) in rejected:
                    continue
                if rule := same_organization_rule(
                    a.words, b.words, institutions=institutions, bracketed_place=bracketed_place
                ):
                    parent[root(a.id)] = root(b.id)
                    rule_of.setdefault(a.id, rule)
                    rule_of.setdefault(b.id, rule)
    by_id = {o.id: o for o in organizations}
    groups: dict[str, list[Organization]] = defaultdict(list)
    for organization_id in rule_of:
        groups[root(organization_id)].append(by_id[organization_id])
    return [(members, {m.id: rule_of[m.id] for m in members}) for members in groups.values() if len(members) > 1]


def _domain(selector: str) -> str | None:
    return registrable_domain(selector.rpartition("@")[2])


def name_prefixes(organization: Organization) -> list[tuple[tuple[str, ...], str]]:
    """The prefixes a unit's name can start with to sit under this one.

    Its name, and an institution's name without the institution word (`rowan university` -> `rowan`).
    """
    prefixes = [(organization.words, "name")]
    if len(organization.words) > 1 and organization.words[-1] in INSTITUTION_WORDS:
        prefixes.append((organization.words[:-1], "core"))
    return [
        (words, via)
        for words, via in prefixes
        if words[-1] not in _FUNCTION_WORDS
        and not (len(words) == 1 and (words[0] in GENERIC_WORDS or len(words[0]) < 4))
    ]


def tail_kind(
    tail: tuple[str, ...],
    *,
    parent: tuple[str, ...],
    via: str,
    is_place: Callable[[str], bool],
    shares_domain: bool,
) -> Literal["unit", "same"] | None:
    """What the words after the parent's name make the organization.

    A unit of it, the same one again, or neither: an unrelated name that only starts the same way
    ("Business Insider" after "Business").
    """
    if not tail or tail[-1] in _FUNCTION_WORDS:
        return None  # an extraction fragment ("Subaru of")
    if via == "core":
        # after "Rowan" from "Rowan University": its own institution word or its initial is the same one
        # ("Rowan U"); another institution word is another institution ("Washington College")
        if tail in {(parent[-1],), (parent[-1][0],)}:
            return "same"
        if all(word in INSTITUTION_WORDS for word in tail):
            return None
    elif all(word in INSTITUTION_WORDS or len(word) == 1 for word in tail):
        return "same"  # Harvard University = Harvard, Wells Fargo Bank, N.A. = Wells Fargo
    place = " ".join(tail[1:])
    if tail[0] == "of" and parent[-1] in _CAMPUS_WORDS and is_place(place):
        return "same"  # West Chester University of PA
    if tail[0] in _SAME_ORG_TAIL_STARTS:
        return "unit" if tail[0] == "of" and is_place(place) else None  # Federal Reserve Bank of Philadelphia
    if shares_domain or any(word in UNIT_WORDS for word in tail) or (len(tail[-1]) >= 4 and is_place(" ".join(tail))):
        return "unit"
    return None


def _as_written(organization: Organization, prefix: tuple[str, ...]) -> str:
    """The prefix as the name writes it ("Rowan", not the key's "rowan") when its words line up."""
    written = " ".join(organization.name.split()[: len(prefix)]).strip(",;:-")
    return written if normalize_name(written) == " ".join(prefix) else " ".join(prefix)


def suggest_parents(
    organizations: list[Organization],
    *,
    is_place: Callable[[str], bool] = lambda _: False,
    is_region: Callable[[str], bool] = lambda _: False,
) -> list[tuple[Organization, Organization, dict, bool]]:
    """(unit, parent, explanation, is_same) for every organization whose name starts with one parent's name.

    `is_same`: the rest of the name only qualifies the parent, so it is the parent again, not a unit.
    """
    by_prefix: dict[tuple[str, ...], list[tuple[Organization, str]]] = defaultdict(list)
    for organization in organizations:
        if is_region(" ".join(organization.words)):
            continue  # a country or state written as an organization is not a parent of every name in it
        for words, via in name_prefixes(organization):
            by_prefix[words].append((organization, via))

    suggestions = []
    for unit in organizations:
        for length in range(len(unit.words) - 1, 0, -1):
            prefix, tail = unit.words[:length], unit.words[length:]
            parents = [
                (p, via)
                for p, via in by_prefix.get(prefix, [])
                if p.id != unit.id
                and (len(prefix) > 1 or p.mentions >= MIN_ONE_WORD_PARENT_MENTIONS or p.domains & unit.domains)
            ]
            if not parents:
                continue
            # duplicates of one parent name: the most mentioned; different parents: the one sharing a domain
            names = {" ".join(p.words) for p, _ in parents}
            if len(names) > 1:
                parents = [(p, via) for p, via in parents if p.domains & unit.domains]
                if len({" ".join(p.words) for p, _ in parents}) != 1:
                    break
            parent, via = max(parents, key=lambda pv: (bool(pv[0].domains & unit.domains), pv[0].mentions))
            shared = sorted(parent.domains & unit.domains)
            kind = tail_kind(tail, parent=parent.words, via=via, is_place=is_place, shares_domain=bool(shared))
            if kind is not None:
                explanation = {"prefix": _as_written(unit, prefix), "via": via, "shared_domains": shared}
                suggestions.append((unit, parent, explanation, kind == "same"))
            break
    return suggestions


async def propose_org_structure(session: "AsyncSession", dataset_id: str) -> dict[str, int]:
    """Suggest `sub_org_of` (or a merge) for organizations whose name starts with another's. Returns counts."""
    merged = await merge_same_organizations(session, dataset_id)
    rows = (await session.execute(_ORGANIZATIONS, {"dataset_id": dataset_id})).all()
    organizations = {
        r.id: Organization(id=r.id, name=r.display_name, words=tuple(r.key.split(" ")), mentions=r.mentions)
        for r in rows
    }
    provisional = {r.id for r in rows if r.is_provisional}
    for organization_id, selector in (await session.execute(_SELECTORS, {"dataset_id": dataset_id})).all():
        if (organization := organizations.get(organization_id)) and (domain := _domain(selector or "")):
            organization.domains.add(domain)
    parent_of = {src: dst for src, dst in (await session.execute(_PARENTS)).all()}

    values = []
    merges = 0
    matches = PostgresEntityMatchRepository(session=session)
    gazetteer = Gazetteer.load()
    regions = {PlaceKind.COUNTRY, PlaceKind.ADMIN1, PlaceKind.REGION}
    is_place = lambda words: bool(words) and bool(gazetteer.candidates(words))  # noqa: E731
    is_region = lambda words: any(place.kind in regions for place in gazetteer.candidates(words))  # noqa: E731
    suggestions = suggest_parents(list(organizations.values()), is_place=is_place, is_region=is_region)
    for unit, parent, explanation, is_same in suggestions:
        if is_same:
            if unit.id in provisional and unit.words != parent.words:
                await matches.create_merge_match(_merge_proposal(dataset_id, unit, parent), commit=False)
                merges += 1
            continue
        if unit.id in parent_of or parent_of.get(parent.id) == unit.id:
            continue
        values.append(
            {
                "dataset_id": dataset_id,
                "src_entity_id": unit.id,
                "dst_entity_id": parent.id,
                "relationship_type": RelationshipType.SUB_ORG_OF,
                "confidence": NAME_CONFIDENCE + (DOMAIN_BONUS if explanation["shared_domains"] else 0),
                "method": RelationshipCandidateMethod.NAME_PREFIX,
                "attributes": {},
                "explanation": {**explanation, "parent": parent.name},
            }
        )
    if values:
        for batch in row_batches(EntityRelationshipCandidateTable, values):
            await session.execute(
                pg_insert(EntityRelationshipCandidateTable)
                .values(batch)
                .on_conflict_do_nothing(constraint="uq_entity_relationship_candidate_triple")
            )
    short_names = await suggest_short_names(session, dataset_id)
    await session.commit()
    logger.info(
        f"Organization structure: {len(values)} sub-unit suggestions, {merges} merge proposals, "
        f"{short_names} short-name suggestions from {len(organizations)} organizations"
    )
    return {"merged": merged, "sub_units": len(values), "same_organization": merges, "short_names": short_names}


SHORT_NAME_SCORE = 0.8
# a bare word needs this many mentions before it is worth an analyst's look
MIN_SHORT_NAME_MENTIONS = 3


def _under_another(organization: Organization, candidates: list[Organization], parent_of: dict[str, str]) -> bool:
    """Whether another of `candidates` is above it in the chart or its name starts it (`Rowan University Soccer`)."""
    ids = {o.id for o in candidates} - {organization.id}
    seen, parent = set(), parent_of.get(organization.id)
    while parent and parent not in seen:
        if parent in ids:
            return True
        seen.add(parent)
        parent = parent_of.get(parent)
    return any(organization.words[: len(o.words)] == o.words for o in candidates if o is not organization)


def short_name_owners(
    words: dict[str, Counter],
    organizations: list[Organization],
    *,
    person_words: set[str],
    parent_of: dict[str, str] | None = None,
) -> dict[str, Organization]:
    """`{word: organization}` for unresolved bare words that are how the data shortens one established organization.

    `Rowan` alone, tagged person or place as often as organization, when Rowan University is the only established
    (canonical) organization whose name starts with it -- sub-organizations named after it count as the same one --
    and no verified person carries the word. A generic or institution word, or one too rarely seen, is left alone.
    """
    by_first: dict[str, list[Organization]] = defaultdict(list)
    for organization in organizations:
        if len(organization.words) > 1:
            by_first[organization.words[0]].append(organization)
    owners: dict[str, Organization] = {}
    for word, tagged in words.items():
        if (
            sum(tagged.values()) < MIN_SHORT_NAME_MENTIONS
            or len(word) < 3
            or not word.isalpha()
            or word in GENERIC_WORDS | INSTITUTION_WORDS | _FUNCTION_WORDS
            or word in person_words
        ):
            continue
        candidates = by_first.get(word, [])
        roots = [o for o in candidates if not _under_another(o, candidates, parent_of or {})]
        if len(roots) == 1:
            owners[word] = roots[0]
    return owners


async def suggest_short_names(session: "AsyncSession", dataset_id: str) -> int:
    """Suggest each bare word `short_name_owners` finds for its organization, in Resolve. Caller commits.

    Accepting attaches every mention of the word, whatever type it was tagged, and retypes them. Returns
    suggestions made.
    """
    words: dict[str, Counter] = defaultdict(Counter)
    for row in (await session.execute(_SHORT_NAMES, {"dataset_id": dataset_id})).all():
        words[row.word][row.entity_type] += row.n
    if not words:
        return 0
    established = [
        Organization(id=row.id, name=row.display_name, words=tuple(row.key.split(" ")), is_verified=row.is_verified)
        for row in (await session.execute(_ORGANIZATIONS, {"dataset_id": dataset_id})).all()
        if not row.is_provisional
    ]
    person_words = set((await session.execute(_VERIFIED_PERSON_WORDS, {"dataset_id": dataset_id})).scalars())
    parent_of = dict((await session.execute(_PARENTS)).tuples().all())
    owners = short_name_owners(words, established, person_words=person_words, parent_of=parent_of)
    matches = PostgresEntityMatchRepository(session=session)
    labels = {"ORGANIZATION": "organization", "PERSON": "person", "LOCATION": "place"}
    for word, organization in owners.items():
        tagged = ", ".join(f"{labels[kind]} {n}" for kind, n in words[word].most_common())
        written = organization.name.split()[0]
        detail = (
            f"“{written}” alone is how the data shortens {organization.name}: the only established organization "
            f"named “{written} …”, and no verified person is called {written}. Tagged {tagged}."
        )
        await matches.create_name_group_match(
            EntityMatchCreate(
                dataset_id=dataset_id,
                entity_id=organization.id,
                normalized_value=word,
                similarity_score=SHORT_NAME_SCORE,
                match_method=EntityMatchMethod.NAME_STRUCTURE,
                explanation=ResolutionExplanation(
                    score=SHORT_NAME_SCORE,
                    band=ResolutionBand.REVIEW,
                    features=[
                        ResolutionFeature(
                            name="name_structure",
                            level=FeatureLevel.STRONG,
                            weight=0.0,
                            contribution=0.0,
                            detail=detail,
                        )
                    ],
                ).model_dump(mode="json"),
            ),
            commit=False,
        )
    return len(owners)


async def merge_same_organizations(session: "AsyncSession", dataset_id: str) -> int:
    """Merge organizations `same_organization_rule` makes one; record the rule on each name group. Returns merges.

    The survivor is the verified member, else the most mentioned; two verified members are left alone.
    Pairs an analyst kept separate (a rejected merge or an unmerged name group) are never merged.
    """
    rows = (await session.execute(_ORGANIZATIONS, {"dataset_id": dataset_id})).all()
    organizations = [
        Organization(
            id=r.id, name=r.display_name, words=tuple(r.key.split(" ")), mentions=r.mentions, is_verified=r.is_verified
        )
        for r in rows
    ]
    key_of = {o.id: " ".join(o.words) for o in organizations}
    id_of_key: dict[str, set[str]] = defaultdict(set)
    for organization_id, key in key_of.items():
        id_of_key[key].add(organization_id)
    rejected: set[frozenset[str]] = set()
    for provisional, name, entity_id in (await session.execute(_REJECTED, {"dataset_id": dataset_id})).all():
        for other in [provisional] if provisional else id_of_key.get(name or "", set()):
            rejected.add(frozenset((other, entity_id)))
    matches = PostgresEntityMatchRepository(session=session)
    gazetteer = Gazetteer.load()
    merged = 0
    regions = {PlaceKind.COUNTRY, PlaceKind.ADMIN1, PlaceKind.REGION}
    # a state or country only: a city in brackets is usually a campus or branch (a sub-organization)
    is_place = lambda text: any(place.kind in regions for place in gazetteer.candidates(text))  # noqa: E731
    for members, rules in same_organization_groups(organizations, rejected=rejected, is_place=is_place):
        if sum(m.is_verified for m in members) > 1:
            continue
        survivor = max(members, key=lambda m: (m.is_verified, m.mentions, m.id))
        for absorbed in members:
            if absorbed is survivor:
                continue
            keys = list((await session.execute(_NAME_KEYS, {"entity_id": absorbed.id})).scalars())
            await fold_entity(session, source_id=absorbed.id, target_id=survivor.id, keep_target_on_conflict=True)
            explanation = ResolutionExplanation(
                score=1.0, band=ResolutionBand.AUTO, auto_rule=rules[absorbed.id], merged_with=absorbed.name
            )
            for key in keys:
                await matches.create_name_group_match(
                    EntityMatchCreate(
                        dataset_id=dataset_id,
                        entity_id=survivor.id,
                        normalized_value=key,
                        similarity_score=1.0,
                        match_method=EntityMatchMethod.NAME_STRUCTURE,
                        explanation=explanation.model_dump(mode="json"),
                    ),
                    confirmed=True,
                    commit=False,
                )
            merged += 1
    await session.commit()
    return merged


def _merge_proposal(dataset_id: str, unit: Organization, parent: Organization) -> EntityMatchCreate:
    detail = f"“{unit.name}” is “{parent.name}” with only “{' '.join(unit.words[len(parent.words) :])}” after it"
    if unit.words[: len(parent.words)] != parent.words:
        detail = f"“{unit.name}” starts like “{parent.name}” and adds only a qualifier"
    return EntityMatchCreate(
        dataset_id=dataset_id,
        entity_id=parent.id,
        provisional_entity_id=unit.id,
        similarity_score=SAME_ORGANIZATION_SCORE,
        match_method=EntityMatchMethod.NAME_STRUCTURE,
        explanation=ResolutionExplanation(
            score=SAME_ORGANIZATION_SCORE,
            band=ResolutionBand.REVIEW,
            features=[
                ResolutionFeature(
                    name="name_structure", level=FeatureLevel.STRONG, weight=0.0, contribution=0.0, detail=detail
                )
            ],
        ).model_dump(mode="json"),
    )
