"""Name suggestions on Elasticsearch: the rows Postgres joins, fetched from the read-model indices.

Relations come from `cipher-mention-relationships` (both mentions folded in), guesses from
`cipher-entity-matches`, unresolved counts and signature addresses from `cipher-mentions`, owners from
`cipher-relationships` and names from `cipher-entities`; `assemble_suggestions` does the rest.
No index of its own: every input already has one.
"""

from typing import override

from cipher.datastores.base.mention_relationship import SIGNATURE_EXTRACTOR
from cipher.datastores.base.name_suggestion import (
    SIGNATURE_PERSON_FIELD,
    SUGGESTED_RELATIONSHIPS,
    SUGGESTION_EXTRACTORS,
    Entities,
    Guesses,
    NameSuggestionRepository,
    Owners,
    assemble_suggestions,
    entity_summary,
    recipient_as_person,
    rows_for_units,
    suggestion_lookups,
)
from cipher.datastores.elasticsearch.indices import (
    ENTITIES,
    ENTITY_MATCHES,
    MENTION_RELATIONSHIPS,
    MENTIONS,
    RELATIONSHIPS,
)
from cipher.datastores.elasticsearch.read_model import bool_query, terms
from cipher.datastores.registry import planned
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import EntityType, RelationshipSource, RelationshipType, SelectorType
from cipher.schemas.graph.organization import NameSuggestion, NameSuggestionAccept, NameSuggestionAccepted
from elasticsearch import AsyncElasticsearch

_SCAN = 10_000


def _missing(field_name: str) -> dict:
    return {"bool": {"must_not": {"exists": {"field": field_name}}}}


def _relation_row(source: dict) -> dict:
    """A relation document as the row Postgres selects (enums by member name, as SQL returns them)."""
    src, dst = source["search"]["src"], source["search"]["dst"]
    relationship = RelationshipType(source["relationship_type"]).name
    default_src = "ORGANIZATION" if relationship == "SUB_ORG_OF" else "PERSON"
    return {
        "id": source["id"],
        "dataset_id": source["dataset_ids"][0],  # as Postgres: one dataset each
        "relationship_type": relationship,
        "extractor": source["extractor"],
        "role": (source.get("attributes") or {}).get("role"),
        "s_type": EntityType(src["entity_type"]).name if src.get("entity_type") else default_src,
        "s_nv": src["normalized_value"],
        "s_text": src["surface_text"],
        "s_eid": src["entity_id"],
        "s_context": src["context"],
        "file_id": src["file_id"],
        "t_type": EntityType(dst["entity_type"]).name if dst.get("entity_type") else "ORGANIZATION",
        "t_nv": dst["normalized_value"],
        "t_text": dst["surface_text"],
        "t_eid": dst["entity_id"],
    }


class ElasticsearchNameSuggestionRepository(NameSuggestionRepository):
    """Name-suggestion reads over the read-model indices."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client

    async def _sources(self, index: str, query: dict, *, includes: list[str] | None = None) -> list[dict]:
        response = await self.client.search(
            index=index, query=query, size=_SCAN, **({"source_includes": includes} if includes else {})
        )
        return [hit["_source"] for hit in response["hits"]["hits"]]

    async def _entities(self, ids: list[str]) -> dict[str, dict]:
        if not ids:
            return {}
        response = await self.client.mget(
            index=ENTITIES.alias,
            ids=ids,
            source_includes=["id", "entity_type", "display_name", "is_verified", "search.is_canonical"],
        )
        return {doc["_id"]: doc["_source"] for doc in response["docs"] if doc.get("found")}

    async def _owners_of_selectors(self, selector_ids: list[str]) -> dict[str, str]:
        """Selector entity id -> the person owning it (a person's own link first, then by edge id)."""
        if not selector_ids:
            return {}
        edges = await self._sources(
            RELATIONSHIPS.alias,
            bool_query(
                filters=[
                    {"term": {"relationship_type": RelationshipType.HAS_SELECTOR.value}},
                    *terms("dst_entity_id", selector_ids),
                ]
            ),
            includes=["id", "src_entity_id", "dst_entity_id", "source"],
        )
        people = {
            entity_id
            for entity_id, entity in (await self._entities(sorted({e["src_entity_id"] for e in edges}))).items()
            if entity["entity_type"] == EntityType.PERSON.value
        }
        owners: dict[str, tuple] = {}
        for edge in edges:
            if edge["src_entity_id"] not in people:
                continue
            rank = (edge["source"] != RelationshipSource.MANUAL.value, edge["id"])
            if edge["dst_entity_id"] not in owners or rank < owners[edge["dst_entity_id"]][0]:
                owners[edge["dst_entity_id"]] = (rank, edge["src_entity_id"])
        return {selector: owner for selector, (_, owner) in owners.items()}

    async def _rows(self, dataset_ids: list[str] | None) -> list[dict]:
        sources = await self._sources(
            MENTION_RELATIONSHIPS.alias,
            bool_query(
                filters=[
                    *terms("extractor", SUGGESTION_EXTRACTORS),
                    _missing("date_reviewed"),
                    *terms("relationship_type", [RelationshipType[name].value for name in SUGGESTED_RELATIONSHIPS]),
                    bool_query(
                        should=[
                            {"term": {"search.src_entity_type": EntityType.SELECTOR.value}},
                            _missing("search.src_entity_id"),
                            _missing("search.dst_entity_id"),
                        ],
                        minimum_should_match=1,
                    ),
                    *terms("dataset_ids", dataset_ids),
                ]
            ),
        )
        rows = [_relation_row(source) for source in sources]
        selector_owners = await self._owners_of_selectors(
            sorted({r["s_eid"] for r in rows if r["s_type"] == "SELECTOR" and r["s_eid"]})
        )
        return [
            row | {"s_owner_id": selector_owners.get(row["s_eid"]) if row["s_type"] == "SELECTOR" else None}
            for row in rows
        ]

    async def _guesses(self, names: list[str]) -> Guesses:
        matches = await self._sources(
            ENTITY_MATCHES.alias,
            bool_query(
                filters=[
                    _missing("mention_id"),
                    _missing("provisional_entity_id"),
                    {"term": {"status": "pending"}},
                    *terms("normalized_value", names),
                ]
            ),
            includes=["id", "dataset_id", "normalized_value", "entity_id", "similarity_score"],
        )
        entities = await self._entities(sorted({m["entity_id"] for m in matches}))
        best: dict[tuple, tuple] = {}
        for match in matches:
            entity = entities.get(match["entity_id"])
            if entity is None:
                continue
            entity_type = EntityType(entity["entity_type"]).name
            key = (match["dataset_id"], match["normalized_value"], entity_type)
            rank = (-match["similarity_score"], match["id"])
            if key not in best or rank < best[key][0]:
                summary = entity_summary(entity["id"], entity_type, entity["display_name"], entity["is_verified"])
                best[key] = (rank, (summary, match["similarity_score"]))
        return {key: guess for key, (_, guess) in best.items()}

    async def _unresolved(self, names: list[str]) -> dict[tuple[str, str], int]:
        response = await self.client.search(
            index=MENTIONS.alias,
            query=bool_query(
                filters=[
                    _missing("entity_id"),
                    {"term": {"entity_attribute": "name"}},
                    *terms("normalized_value", names),
                ]
            ),
            size=0,
            aggs={
                "groups": {
                    "multi_terms": {
                        "terms": [{"field": "dataset_ids"}, {"field": "normalized_value"}],
                        "size": 65_536,
                    }
                }
            },
        )
        return {tuple(b["key"]): b["doc_count"] for b in response["aggregations"]["groups"]["buckets"]}

    async def _owners(self, file_ids: list[str]) -> Owners:
        if not file_ids:
            return {}
        addresses = await self._sources(
            MENTIONS.alias,
            bool_query(
                filters=[
                    {"term": {"extractor": SIGNATURE_EXTRACTOR}},
                    {"term": {"field_path": SIGNATURE_PERSON_FIELD}},
                    {"term": {"selector_type": SelectorType.EMAIL.value}},
                    {"term": {"mentioned_type": MentionedType.STRUCTURED_FIELD.value}},
                    *terms("file_id", file_ids),
                    {"exists": {"field": "entity_id"}},
                ]
            ),
            includes=["id", "file_id", "entity_id", "surface_text"],
        )
        edges = await self._sources(
            RELATIONSHIPS.alias,
            bool_query(
                filters=[
                    {"term": {"relationship_type": RelationshipType.HAS_SELECTOR.value}},
                    *terms("dst_entity_id", sorted({a["entity_id"] for a in addresses})),
                ]
            ),
            includes=["src_entity_id", "dst_entity_id"],
        )
        people = {
            entity_id: entity
            for entity_id, entity in (await self._entities(sorted({e["src_entity_id"] for e in edges}))).items()
            if entity["entity_type"] == EntityType.PERSON.value
        }
        owners_of: dict[str, list[str]] = {}
        for edge in edges:
            if edge["src_entity_id"] in people:
                owners_of.setdefault(edge["dst_entity_id"], []).append(edge["src_entity_id"])
        chosen: dict[str, tuple] = {}
        for address in addresses:
            for person_id in owners_of.get(address["entity_id"], []):
                rank = (address["id"], person_id)
                if address["file_id"] not in chosen or rank < chosen[address["file_id"]][0]:
                    chosen[address["file_id"]] = (rank, person_id, address["surface_text"])
        return {
            file_id: (
                entity_summary(
                    person_id, "PERSON", people[person_id]["display_name"], people[person_id]["is_verified"]
                ),
                address,
            )
            for file_id, (_, person_id, address) in chosen.items()
        }

    async def _resolved(self, entity_ids: list[str]) -> Entities:
        return {
            entity_id: (
                entity_summary(entity_id, EntityType(e["entity_type"]).name, e["display_name"], e["is_verified"]),
                not e["search"]["is_canonical"] and e["entity_type"] != EntityType.SELECTOR.value,
            )
            for entity_id, e in (await self._entities(entity_ids)).items()
        }

    @override
    async def list_suggestions(
        self, *, unit_ids: set[str] | None = None, dataset_ids: list[str] | None = None
    ) -> list[NameSuggestion]:
        rows = await self._rows(dataset_ids)
        if not rows:
            return []
        rows = [recipient_as_person(row) for row in rows]
        guesses = await self._guesses(suggestion_lookups(rows)[0])
        rows = rows_for_units(rows, guesses=guesses, unit_ids=unit_ids)
        if not rows:
            return []
        names, file_ids, entity_ids = suggestion_lookups(rows)
        return assemble_suggestions(
            rows=rows,
            guesses=guesses,
            unresolved=await self._unresolved(names),
            owners=await self._owners(file_ids),
            entities=await self._resolved(entity_ids),
            unit_ids=unit_ids,
        )

    @override
    @planned
    async def accept(self, decision: NameSuggestionAccept, *, reviewed_by: str | None) -> NameSuggestionAccepted:
        raise NotImplementedError

    @override
    @planned
    async def dismiss(self, mention_relationship_ids: list[str], *, reviewed_by: str | None = None) -> int:
        raise NotImplementedError
