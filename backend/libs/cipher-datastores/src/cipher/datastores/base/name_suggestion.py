"""Name-suggestion reads and writes the API uses, independent of the backend that stores them.

A signature says "Nina Abbott-Reyes works at Lambda Labs Inc." long before either name is resolved to an
entity. The relationship is offered per *name pair*, with what each name might be: the entity it resolved to,
the resolver's best guess, or the person who owns the sending address. Each backend fetches the rows;
`assemble_suggestions` turns them into suggestions, so both shape them identically. See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from collections import Counter, defaultdict

from cipher.datastores.base.mention_relationship import SIGNATURE_EXTRACTOR
from cipher.datastores.postgres.utils import normalize_name
from cipher.schemas.graph.entity import EntitySummary
from cipher.schemas.graph.ontology import EntityType, RelationshipType
from cipher.schemas.graph.organization import (
    NameSuggestion,
    NameSuggestionAccept,
    NameSuggestionAccepted,
    NameSuggestionSide,
)

SUGGESTION_EXTRACTORS = ("signature", "membership")
"""Producers of the person -> organization edges offered: signatures (employed_by, sub_org_of), memberships."""
SIGNATURE_PERSON_FIELD = "signature.person"
SUGGESTED_RELATIONSHIPS = ("EMPLOYED_BY", "MEMBER_OF", "SUB_ORG_OF")

Guesses = dict[tuple[str, str, str], tuple[EntitySummary, float]]
"""(dataset id, name key, entity type name) -> the resolver's top pending guess and its score."""
Owners = dict[str, tuple[EntitySummary, str]]
"""File id -> the person owning the address the signature was confirmed against, and that address."""
Entities = dict[str, tuple[EntitySummary, bool]]
"""Entity id -> the entity and whether it is provisional."""


def entity_summary(entity_id: str, entity_type: str, display_name: str, is_verified: bool) -> EntitySummary:
    """An entity summary from raw fields; `entity_type` by member name (`PERSON`), as SQL returns it."""
    return EntitySummary(
        id=entity_id, entity_type=EntityType[entity_type], display_name=display_name, is_verified=is_verified
    )


def recipient_as_person(row: dict) -> dict:
    """A membership's To address stands for the person: named by its display name, grouped by it."""
    if row["s_type"] != "SELECTOR":
        return row | {"s_address": None}
    address, name = row["s_nv"], row["s_context"]
    return row | {
        "s_type": "PERSON",
        "s_eid": None,
        "s_address": address,
        "s_text": name or address,
        "s_nv": normalize_name(name) if name else address,
    }


def suggestion_lookups(rows: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """What to fetch for `rows`: name keys, file ids and resolved entity ids."""
    names = sorted({r["s_nv"] for r in rows} | {r["t_nv"] for r in rows})
    file_ids = sorted({r["file_id"] for r in rows if r["file_id"]})
    entity_ids = sorted(
        {r["s_eid"] for r in rows if r["s_eid"]}
        | {r["t_eid"] for r in rows if r["t_eid"]}
        | {r["s_owner_id"] for r in rows if r["s_owner_id"]}
    )
    return names, file_ids, entity_ids


def rows_for_units(rows: list[dict], *, guesses: Guesses, unit_ids: set[str] | None) -> list[dict]:
    """Drop rows `assemble_suggestions` would filter out for `unit_ids`, before the per-row lookups.

    Keeps at least what it keeps: a name pair whose organization end is (or is guessed to be) a unit,
    the pairs of a name proposed as a sub-unit of one, or (`unit_ids=None`) pairs with no organization yet.
    """
    targets: dict[tuple, set[str]] = defaultdict(set)
    for r in rows:
        key = (r["dataset_id"], r["t_type"], r["t_nv"])
        if r["t_eid"]:
            targets[key].add(r["t_eid"])
        if guess := guesses.get((r["dataset_id"], r["t_nv"], r["t_type"])):
            targets[key].add(guess[0].id)
    if unit_ids is None:
        return [r for r in rows if not targets[(r["dataset_id"], r["t_type"], r["t_nv"])]]
    in_scope = {key for key, ids in targets.items() if ids & unit_ids}
    sub_unit_names = {
        (r["dataset_id"], r["s_nv"])
        for r in rows
        if r["relationship_type"] == RelationshipType.SUB_ORG_OF.name
        and (r["dataset_id"], r["t_type"], r["t_nv"]) in in_scope
    }
    return [
        r
        for r in rows
        if (r["dataset_id"], r["t_type"], r["t_nv"]) in in_scope or (r["dataset_id"], r["t_nv"]) in sub_unit_names
    ]


def assemble_suggestions(
    *,
    rows: list[dict],
    guesses: Guesses,
    unresolved: dict[tuple[str, str], int],
    owners: Owners,
    entities: Entities,
    unit_ids: set[str] | None,
) -> list[NameSuggestion]:
    """Group relation rows (already passed through `recipient_as_person`) into name-pair suggestions.

    `unit_ids=None` keeps the ones whose organization end has no entity and no guess at all; otherwise
    the ones whose organization end is (or is guessed to be) a unit in `unit_ids`, plus the people of a
    name proposed as a sub-unit of one.
    """
    groups: dict[tuple, list] = defaultdict(list)
    for r in sorted(rows, key=lambda row: row["id"]):
        groups[
            (
                r["dataset_id"],
                r["extractor"],
                r["relationship_type"],
                r["s_type"],
                r["s_nv"],
                r["t_type"],
                r["t_nv"],
            )
        ].append(r)

    def member_owner(m: dict) -> tuple[EntitySummary, str] | None:
        """Signatures: who owns the sending address; memberships: who owns the To address."""
        if m["extractor"] == SIGNATURE_EXTRACTOR:
            return owners.get(m["file_id"])
        return (entities[m["s_owner_id"]][0], m["s_address"]) if m["s_owner_id"] in entities else None

    def side(dataset_id, entity_type, nv, members, prefix) -> NameSuggestionSide:
        entity_ids = Counter(m[f"{prefix}_eid"] for m in members if m[f"{prefix}_eid"])
        entity, provisional = (
            entities.get(entity_ids.most_common(1)[0][0], (None, False)) if entity_ids else (None, False)
        )
        guess = guesses.get((dataset_id, nv, entity_type)) if entity is None else None
        owner = None
        if prefix == "s" and entity is None:
            found = [o for m in members if (o := member_owner(m))]
            by_owner = {o[0].id: o for o in found}
            owned = Counter(o[0].id for o in found)
            owner = by_owner[owned.most_common(1)[0][0]] if owned else None
        return NameSuggestionSide(
            name=Counter(m[f"{prefix}_text"] for m in members).most_common(1)[0][0],
            normalized_value=nv,
            entity_type=EntityType[entity_type],
            entity=entity,
            entity_is_provisional=provisional,
            guess=guess[0] if guess else None,
            guess_score=guess[1] if guess else None,
            owner=owner[0] if owner else None,
            owner_address=owner[1] if owner else None,
            unresolved_mentions=unresolved.get((dataset_id, nv), 0),
        )

    suggestions = []
    for (dataset_id, extractor, rel_type, s_type, s_nv, t_type, t_nv), members in groups.items():
        roles = Counter(m["role"] for m in members if m["role"])
        suggestions.append(
            NameSuggestion(
                dataset_id=dataset_id,
                extractor=extractor,
                relationship_type=RelationshipType[rel_type],
                source=side(dataset_id, s_type, s_nv, members, "s"),
                target=side(dataset_id, t_type, t_nv, members, "t"),
                role=roles.most_common(1)[0][0] if roles else None,
                sightings=len(members),
                mention_relationship_ids=[m["id"] for m in members],
            )
        )

    def org_id(s: NameSuggestionSide) -> str | None:
        pick = s.entity or s.guess
        return pick.id if pick else None

    if unit_ids is None:
        return sorted(
            (s for s in suggestions if org_id(s.target) is None and s.relationship_type != RelationshipType.SUB_ORG_OF),
            key=lambda s: (s.target.name.casefold(), -s.sightings),
        )
    # a name proposed as a sub-unit of an in-scope unit brings its people along
    sub_unit_names = {
        (s.dataset_id, s.source.normalized_value)
        for s in suggestions
        if s.relationship_type == RelationshipType.SUB_ORG_OF and org_id(s.target) in unit_ids
    }
    return sorted(
        (
            s
            for s in suggestions
            if org_id(s.target) in unit_ids or (s.dataset_id, s.target.normalized_value) in sub_unit_names
        ),
        key=lambda s: (s.relationship_type != RelationshipType.SUB_ORG_OF, -s.sightings),
    )


class NameSuggestionRepository(ABC):
    """Name-level relationship suggestions from email signatures and memberships."""

    @abstractmethod
    async def list_suggestions(
        self, *, unit_ids: set[str] | None = None, dataset_ids: list[str] | None = None
    ) -> list[NameSuggestion]:
        """Suggestions whose organization end is (or is guessed to be) one of `unit_ids` (None: no organization yet)."""

    @abstractmethod
    async def accept(self, decision: NameSuggestionAccept, *, reviewed_by: str | None) -> NameSuggestionAccepted:
        """Settle both names (attach, create if asked, confirm), add the edge, and retire the suggestion."""

    @abstractmethod
    async def dismiss(self, mention_relationship_ids: list[str], *, reviewed_by: str | None = None) -> int:
        """Never offer these again; the names themselves stay in the Resolve queue."""
