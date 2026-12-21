"""Organization views on Elasticsearch: structure, the unit tree, a unit's people and pending suggestions.

Hierarchies are small, so the `sub_org_of` walks happen here over `cipher-relationships` (confirmed edges)
and `cipher-relationship-candidates` (pending suggestions), in the order Postgres's recursive queries
return, and entities come from `cipher-entities`.
"""

from cipher.datastores.base.entity import scope_tree
from cipher.datastores.elasticsearch.indices import ENTITIES, MENTIONS, RELATIONSHIP_CANDIDATES, RELATIONSHIPS
from cipher.datastores.elasticsearch.read_model import bool_query, distinct_count, mget_sources, scan_sources, terms
from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.entity import EntitySummary
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.ontology import EntityType, RelationshipSource, RelationshipType
from cipher.schemas.graph.organization import (
    MEMBERSHIP_RELATIONSHIPS,
    OrganizationAffiliation,
    OrganizationMember,
    OrganizationPeopleParameters,
    OrganizationPeopleSortField,
    OrganizationPerson,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    OrganizationTreeNode,
    PaginatedOrganizationPeople,
)
from elasticsearch import AsyncElasticsearch

_MEMBERSHIP = {t.value for t in MEMBERSHIP_RELATIONSHIPS}
_SUB_ORG_OF = RelationshipType.SUB_ORG_OF.value


def _indices() -> tuple[str, str, str, str]:

    return ENTITIES.alias, RELATIONSHIPS.alias, RELATIONSHIP_CANDIDATES.alias, MENTIONS.alias


def _name(entity: dict) -> bytes:
    return (entity.get("display_name") or "").encode()


def _normalized(entity: dict) -> bytes:
    return (entity.get("display_name_normalized") or "").encode()


def _summary(entity: dict) -> EntitySummary:
    return EntitySummary.model_validate(
        {k: entity[k] for k in ("id", "entity_type", "display_name", "is_verified", "is_provisional") if k in entity}
    )


async def _edges(client: AsyncElasticsearch, index: str, filters: list[dict]) -> list[dict]:
    return [doc async for doc in scan_sources(client, index, query=bool_query(filters=filters), includes=["*"])]


def _in_datasets(source: dict | None, dataset_ids: list[str]) -> bool:
    return bool(set(dataset_ids) & set((source or {}).get("dataset_ids") or []))


async def sub_org_links(client: AsyncElasticsearch, *, dataset_ids: list[str] | None) -> list[tuple[str, str]]:
    """Confirmed `sub_org_of` edges `(child_id, parent_id)`, both units in `dataset_ids` when given."""
    entities, relationships, _, _ = _indices()
    edges = await _edges(client, relationships, [{"term": {"relationship_type": _SUB_ORG_OF}}])
    links = [(e["src_entity_id"], e["dst_entity_id"]) for e in edges]
    if not dataset_ids:
        return links
    found = await mget_sources(client, entities, sorted({unit for link in links for unit in link}))
    return [link for link in links if all(_in_datasets(found.get(unit), dataset_ids) for unit in link)]


async def _parent(client: AsyncElasticsearch, relationships: str, entities: str, child_id: str) -> dict | None:
    """The first (by id) organization `child_id` is `sub_org_of`."""
    edges = await _edges(
        client, relationships, [{"term": {"src_entity_id": child_id}}, {"term": {"relationship_type": _SUB_ORG_OF}}]
    )
    parents = await mget_sources(client, entities, sorted({e["dst_entity_id"] for e in edges}))
    return parents[min(parents)] if parents else None


async def structure(client: AsyncElasticsearch, entity_id: str, *, limit: int = 200) -> OrganizationStructure:
    """Parent chain, sub-units, locations and people of an organization, read from its edges."""
    entities, relationships, _, _ = _indices()
    ancestors: list[EntitySummary] = []
    seen, current = {entity_id}, entity_id
    while (parent := await _parent(client, relationships, entities, current)) is not None and parent["id"] not in seen:
        ancestors.append(_summary(parent))
        seen.add(parent["id"])
        current = parent["id"]

    async def linked(*, outgoing: bool, types: list[RelationshipType]) -> list[tuple[dict, dict]]:
        near, far = ("src_entity_id", "dst_entity_id") if outgoing else ("dst_entity_id", "src_entity_id")
        edges = await _edges(
            client, relationships, [{"term": {near: entity_id}}, *terms("relationship_type", [t.value for t in types])]
        )
        found = await mget_sources(client, entities, [e[far] for e in edges])
        rows = [(found[e[far]], e) for e in edges if e[far] in found]
        rows.sort(key=lambda row: (_name(row[0]), row[0]["id"], row[1]["id"]))
        return rows[:limit]

    children = await linked(outgoing=False, types=[RelationshipType.SUB_ORG_OF])
    locations = await linked(outgoing=True, types=[RelationshipType.LOCATED_IN])
    members = await linked(outgoing=False, types=list(MEMBERSHIP_RELATIONSHIPS))
    return OrganizationStructure(
        ancestors=ancestors,
        children=[_summary(e) for e, _ in children],
        locations=[_summary(e) for e, _ in locations],
        members=[
            OrganizationMember(
                entity=_summary(e),
                relationship_type=RelationshipType(edge["relationship_type"]),
                role=(edge.get("attributes") or {}).get("role"),
            )
            for e, edge in members
        ],
    )


async def _top(client: AsyncElasticsearch, relationships: str, entity_id: str) -> str:
    seen, current = {entity_id}, entity_id
    while True:
        edges = await _edges(
            client, relationships, [{"term": {"src_entity_id": current}}, {"term": {"relationship_type": _SUB_ORG_OF}}]
        )
        parent_id = min((e["dst_entity_id"] for e in edges), default=None)
        if parent_id is None or parent_id in seen:
            return current
        seen.add(parent_id)
        current = parent_id


async def _subtree(client: AsyncElasticsearch, root_id: str, *, include_suggested: bool) -> list[tuple]:
    """`(id, parent_id, suggestion_id)` rows: `root_id` and every unit `sub_org_of` it, transitively (distinct rows)."""
    _, relationships, candidates, _ = _indices()
    rows = {(root_id, None, None)}
    frontier = {root_id}
    while frontier:
        links = [
            (e["src_entity_id"], e["dst_entity_id"], None)
            for e in await _edges(
                client,
                relationships,
                [*terms("dst_entity_id", sorted(frontier)), {"term": {"relationship_type": _SUB_ORG_OF}}],
            )
        ]
        if include_suggested:
            links += [
                (c["src_entity_id"], c["dst_entity_id"], c["id"])
                for c in await _edges(
                    client,
                    candidates,
                    [
                        *terms("dst_entity_id", sorted(frontier)),
                        {"term": {"relationship_type": _SUB_ORG_OF}},
                        {"term": {"status": "pending"}},
                    ],
                )
            ]
        new = {link for link in links if link not in rows}
        rows |= new
        frontier = {child for child, _, _ in new}
    return sorted(rows, key=lambda r: (r[0], r[1] or "", r[2] or ""))


async def _person_edges(
    client: AsyncElasticsearch, unit_ids: list[str], *, dataset_ids: list[str] | None = None
) -> list[tuple[dict, str, str]]:
    """Every person<->organization edge touching `unit_ids`, either direction: `(edge, person_id, unit_id)`.

    With `dataset_ids`, only edges found there, or analyst-made ones (no datasets) on a person who is in them.
    """
    entities, relationships, _, _ = _indices()
    out = [
        (e, e["src_entity_id"], e["dst_entity_id"])
        for e in await _edges(client, relationships, terms("dst_entity_id", unit_ids))
    ] + [
        (e, e["dst_entity_id"], e["src_entity_id"])
        for e in await _edges(client, relationships, terms("src_entity_id", unit_ids))
    ]
    people = await mget_sources(client, entities, sorted({person for _, person, _ in out}))
    rows = [row for row in out if people.get(row[1], {}).get("entity_type") == EntityType.PERSON.value]
    if not dataset_ids:
        return rows
    return [
        (edge, person, unit)
        for edge, person, unit in rows
        if _in_datasets(edge, dataset_ids)
        or (not edge.get("dataset_ids") and _in_datasets(people[person], dataset_ids))
    ]


async def tree(client: AsyncElasticsearch, entity_id: str, *, dataset_ids: list[str] | None = None) -> OrganizationTree:
    """The hierarchy `entity_id` belongs to, rooted at its top-most ancestor, with people counts per unit."""
    entities, relationships, _, _ = _indices()
    root_id = await _top(client, relationships, entity_id)
    rows = await _subtree(client, root_id, include_suggested=True)
    found = await mget_sources(client, entities, [r[0] for r in rows], include_search=True)
    ordered = sorted(
        (r for r in rows if r[0] in found),
        key=lambda r: (r[2] is not None, _normalized(found[r[0]]), r[0], (r[1] or "").encode(), (r[2] or "").encode()),
    )
    counts: dict[str, tuple[set, set]] = {}
    for edge, person, unit in await _person_edges(client, sorted({r[0] for r in rows}), dataset_ids=dataset_ids):
        members, connected = counts.setdefault(unit, (set(), set()))
        (members if edge["relationship_type"] in _MEMBERSHIP else connected).add(person)
    seen: set[str] = set()
    nodes = []
    for unit_id, parent_id, suggestion_id in ordered:
        if unit_id in seen:
            continue
        seen.add(unit_id)
        members, connected = counts.get(unit_id, (set(), set()))
        nodes.append(
            OrganizationTreeNode(
                entity=_summary(found[unit_id]),
                parent_id=parent_id,
                suggestion_id=suggestion_id,
                tags=found[unit_id].get("tags") or [],
                member_count=len(members),
                connected_count=len(connected),
            )
        )
    result = OrganizationTree(root_id=root_id, nodes=nodes)
    if not dataset_ids:
        return result
    in_scope = {node.entity.id for node in nodes if _in_datasets(found[node.entity.id], dataset_ids)}
    return scope_tree(result, in_scope=in_scope, entity_id=entity_id)


def _contains(value: str | None, needle: str) -> bool:
    return value is not None and needle.lower() in value.lower()


async def people(
    client: AsyncElasticsearch, entity_id: str, request: OrganizationPeopleParameters
) -> PaginatedOrganizationPeople:
    """People on an organization unit (and optionally every unit below it), one row per edge."""
    entities, _, _, mentions = _indices()
    units = (
        sorted({r[0] for r in await _subtree(client, entity_id, include_suggested=False)})
        if request.include_sub_units
        else [entity_id]
    )
    rows = await _person_edges(client, units, dataset_ids=request.dataset_ids)
    found = await mget_sources(client, entities, sorted({p for _, p, _ in rows} | {u for _, _, u in rows}))
    kept = []
    for edge, person_id, unit_id in rows:
        person, unit = found.get(person_id), found.get(unit_id)
        if person is None or unit is None:
            continue
        is_member = edge["relationship_type"] in _MEMBERSHIP
        role = (edge.get("attributes") or {}).get("role")
        if request.relationship_types and edge["relationship_type"] not in {
            t.value for t in request.relationship_types
        }:
            continue
        if request.sources and edge["source"] not in {s.value for s in request.sources}:
            continue
        if request.query and not _contains(person["display_name"], request.query):
            continue
        if request.role and not _contains(role, request.role):
            continue
        if request.unit and not _contains(unit["display_name"], request.unit):
            continue
        if request.is_verified is not None and person["is_verified"] != request.is_verified:
            continue
        kept.append((edge, person, unit, role, is_member))
    activity: dict[str, tuple[int, int]] = {}
    for person_id in sorted({person["id"] for _, person, _, _, _ in kept}):
        query = bool_query(filters=[{"term": {"entity_id": person_id}}, *terms("dataset_ids", request.dataset_ids)])
        count = (await client.count(index=mentions, query=query))["count"]
        activity[person_id] = (count, await distinct_count(client, mentions, query=query, field_name="search.source"))

    def sort_value(row: tuple):  # noqa: ANN202
        edge, person, unit, role, _ = row
        mention_count, file_count = activity[person["id"]]
        return {
            OrganizationPeopleSortField.DISPLAY_NAME: _normalized(person),
            OrganizationPeopleSortField.ROLE: role.encode() if role is not None else None,
            OrganizationPeopleSortField.UNIT: _normalized(unit),
            OrganizationPeopleSortField.RELATIONSHIP_TYPE: RelationshipType(edge["relationship_type"]).name.encode(),
            OrganizationPeopleSortField.SOURCE: RelationshipSource(edge["source"]).name.encode(),
            OrganizationPeopleSortField.MENTION_COUNT: mention_count,
            OrganizationPeopleSortField.FILE_COUNT: file_count,
            OrganizationPeopleSortField.DATE_OBSERVED_END: edge.get("date_observed_end"),
        }[request.sort_by]

    kept.sort(key=lambda row: (_normalized(row[1]), row[0]["id"]))
    present = [row for row in kept if sort_value(row) is not None]
    missing = [row for row in kept if sort_value(row) is None]
    present.sort(key=sort_value, reverse=request.sort_order == SortOrder.DESC)
    page = (present + missing)[request.offset : request.offset + request.limit]
    data = [
        OrganizationPerson(
            relationship_id=edge["id"],
            person=_summary(person),
            unit=_summary(unit),
            relationship_type=RelationshipType(edge["relationship_type"]),
            affiliation=OrganizationAffiliation.MEMBER if is_member else OrganizationAffiliation.CONNECTED,
            role=role,
            source=RelationshipSource(edge["source"]),
            mention_count=activity[person["id"]][0],
            file_count=activity[person["id"]][1],
            date_observed_start=edge.get("date_observed_start"),
            date_observed_end=edge.get("date_observed_end"),
        )
        for edge, person, unit, role, is_member in page
    ]
    return PaginatedOrganizationPeople(total=len(kept), page=request.page, limit=request.limit, data=data)


async def suggestions(
    client: AsyncElasticsearch, entity_id: str, *, dataset_ids: list[str] | None = None, limit: int = 100
) -> list[OrganizationSuggestion]:
    """Pending suggestions on this unit or anything below it (suggested units included), most confident first.

    Also the parents this unit itself is proposed under.
    """
    entities, _, candidates, _ = _indices()
    scope = sorted({r[0] for r in await _subtree(client, entity_id, include_suggested=True)})
    pending = await _edges(
        client,
        candidates,
        [{"term": {"status": "pending"}}, *terms("dst_entity_id", scope), *terms("dataset_id", dataset_ids)],
    )
    pending += await _edges(
        client,
        candidates,
        [
            {"term": {"status": "pending"}},
            {"term": {"src_entity_id": entity_id}},
            {"term": {"relationship_type": _SUB_ORG_OF}},
            *terms("dataset_id", dataset_ids),
        ],
    )
    found = await mget_sources(
        client, entities, [c["src_entity_id"] for c in pending] + [c["dst_entity_id"] for c in pending]
    )
    rows = []
    for candidate in pending:
        member, unit = found.get(candidate["src_entity_id"]), found.get(candidate["dst_entity_id"])
        if member is None or unit is None:
            continue
        is_membership = (
            candidate["relationship_type"] in _MEMBERSHIP and member["entity_type"] == EntityType.PERSON.value
        )
        if is_membership or candidate["relationship_type"] == _SUB_ORG_OF:
            rows.append((candidate, member, unit))
    rows.sort(key=lambda r: (-r[0]["confidence"], _normalized(r[1]), r[0]["id"]))
    return [
        OrganizationSuggestion(
            candidate_id=candidate["id"],
            entity=_summary(member),
            unit=_summary(unit),
            relationship_type=RelationshipType(candidate["relationship_type"]),
            method=RelationshipCandidateMethod(candidate["method"]),
            role=(candidate.get("attributes") or {}).get("role"),
            confidence=candidate["confidence"],
            explanation=candidate.get("explanation"),
        )
        for candidate, member, unit in rows[:limit]
    ]
