"""Entity resolution, match + decide: unresolved name mentions -> entities, one unit at a time.

A **unit** is one name key (`normalize_name`) -- every unresolved name mention with it, of any
type, plus the person/organization entities whose display name has it. Steps
(`resolve_entities_workflow`; the stage around it is `resolution.resolution_workflow`):

1. **Same names** (`_settle_same_names`) -- auto-created entities of the keeper's type fold into
   it; the unit's names attach to an auto-created keeper when their type agrees; same name /
   other type becomes a merge suggestion. A verified entity is never assumed from its name.
2. **Match names** (`_resolve_groups`, a chunk at a time) -- block candidates (`get_resolution_candidates`: selector,
   exact name, `entity_name_key`, trigram), score them (Fellegi-Sunter, `entity_resolution`),
   then `decide()`: attach on the one safe rule (exact header identifier + name), a pending
   group-level `entity_match` per review-band candidate, or -- nothing matched -- one
   auto-created entity for a trustworthy typed unit.
3. **Match new entities** (`_score_entities`, a chunk at a time) -- auto-created entities new since the last run
   against other entities: merge suggestions for the review band, on the smaller side.

Re-runnable: reads only `entity_id IS NULL` mentions and upserts suggestions without touching
analyst decisions. `reset-entities` clears it all. Design: `docs/entity-resolution.md` §1.
"""

import asyncio
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from typing import Any, NamedTuple, Protocol

from loguru import logger
from sqlalchemy import String, any_, bindparam, cast, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import (
    PostgresEntityMatchRepository,
    PostgresEntityRepository,
    PostgresMentionRepository,
)
from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.display_name import refresh_display_names
from cipher.datastores.postgres.repositories.entity import NAME_TRGM_FLOOR, CandidateRequest
from cipher.datastores.postgres.repositories.entity_evidence import refresh_entity_evidence
from cipher.datastores.postgres.repositories.mention import in_dataset
from cipher.datastores.postgres.repositories.name_group import refresh_name_groups
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.postgres.tables.entity import EntityTable, is_canonical_entity, resolvable_in
from cipher.datastores.postgres.tables.entity_evidence import EntityEvidenceTable
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.entity_name_key import EntityNameKeyTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.mention_relationship import MentionRelationshipTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.tables.selector import SelectorTable
from cipher.datastores.postgres.utils import affected_rows, any_of, engine_of, normalize_name
from cipher.names import (
    entity_keys,
    fold,
    has_legal_form,
    is_function_words,
    known_given_names,
    parse_name,
    pick_display_name,
    same_person,
    short_name_refers_to,
    to_latin,
)
from cipher.names.display import NameKind
from cipher.orchestration.ambiguous_names import mark_ambiguous_names, take_apart_shared_words
from cipher.orchestration.entity_resolution import (
    CandidateScoringInput,
    MentionScoringInput,
    ScoredCandidate,
    build_explanation,
    decide,
    dominant_method,
    merge_rule,
    score_candidate,
)
from cipher.schemas.graph.entity import EntityCreate
from cipher.schemas.graph.entity_match import EntityMatchCreate, EntityMatchMethod, EntityMatchStatus
from cipher.schemas.graph.entity_resolution import (
    DEFAULT_RESOLUTION_CONFIG,
    EntityResolutionConfig,
    FeatureLevel,
    ResolutionBand,
    ResolutionCandidate,
    ResolutionExplanation,
    ResolutionFeature,
)
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipType
from cipher.schemas.interaction.tag import TagTargetType

_NAME_TYPES = [EntityType.PERSON, EntityType.ORGANIZATION]
_NAMED_THING_TYPES = [EntityType.PRODUCT, EntityType.GROUP]
_REVIEW_ROWS_PER_GROUP = 5
_NAME_CHUNK = 100  # names or entities resolved together: one query per kind, one commit
_KEY_PROBE_CHUNK = 10000  # single-column key values per IN clause


_NAME_KINDS: dict[EntityType, NameKind] = {EntityType.PERSON: "person", EntityType.ORGANIZATION: "organization"}


def _group_name(group: dict) -> str:
    """The name a group is scored and created under: `pick_display_name` over its spellings."""
    counts = Counter(t for t in group["surface_texts"] if t and t.strip())
    if not counts:
        return group["surface_texts"][0]
    kind = _NAME_KINDS.get(group["entity_type"], "other")
    return pick_display_name(counts, kind=kind, own_names=group.get("own_surface_texts") or ())


class _NameWords(NamedTuple):
    """How this dataset's full person names use single words."""

    given: frozenset[str] = frozenset()
    """Used as a given name more than as a surname (`Daniel`, not `Trump`)."""
    shared_given: frozenset[str] = frozenset()
    """The given name of two or more different full names (`Daniel` of Daniel Park and Daniel Smith)."""
    surnames: frozenset[str] = frozenset()
    """Seen as a surname at least 3 times and 3x as often as a given name (compared as a surname)."""


def _name_words(names: list[str]) -> _NameWords:
    """Count each distinct full person name's given name and surname."""
    as_surname: Counter = Counter()
    as_given: Counter = Counter()
    for name in {normalize_name(n): n for n in names}.values():
        parsed = parse_name(name)
        if parsed.given_primary and parsed.primary_surname:
            as_surname[fold(to_latin(parsed.primary_surname))] += 1
            as_given[fold(to_latin(parsed.given_primary))] += 1
    return _NameWords(
        given=frozenset(w for w, n in as_given.items() if n > as_surname[w]),
        shared_given=frozenset(w for w, n in as_given.items() if n >= 2 and n > as_surname[w]),
        surnames=frozenset(w for w, n in as_surname.items() if n >= 3 and n >= 3 * as_given[w]),
    )


def _word(key: str) -> str:
    return fold(to_latin(key))


def _is_bare_given_name(group: dict, given_words: frozenset[str]) -> bool:
    """A one-word name the dataset uses as someone's given name (`Daniel`).

    It never becomes an entity of its own -- it could be any of those people. In-document linking
    attaches it where a full name is in the same file; the rest wait in the Resolve queue. A one-word
    surname (`Trump`) or a name no full name uses (`Marcie`) can still become an entity. Names NER
    tagged as an organization count too (`Steve`, `Bill`): a given name is a person far more often.
    """
    key = group["normalized_value"]
    return group["entity_type"] in _NAME_TYPES and " " not in key and _word(key) in given_words


def _can_create(group: dict, config: EntityResolutionConfig, given_words: frozenset[str] = frozenset()) -> bool:
    """Would this group become an auto-created entity when nothing verified matches it?"""
    trustworthy = group["from_structured"] or len(group["mention_ids"]) >= config.min_mentions
    return (
        group["entity_type"] is not None
        and config.create_provisional
        and trustworthy
        and not _is_bare_given_name(group, given_words)
        and not group.get("type_undecided")
    )


def _unit_order(group: dict) -> tuple:
    """Most mentions first, then more words, then the key: the same order whatever the arrival order."""
    key = group["normalized_value"]
    return (-len(group["mention_ids"]), -len(key.split()), key)


def _provenance_for_group(group: dict) -> str:
    """Mention provenance for the scorer's prior -- structured header vs prose."""
    return "email_header" if group["from_structured"] else "text"


def _is_meaningful_name(normalized_value: str) -> bool:
    """Reject 'names' that are only punctuation (a parser artefact) or only function words (`The`)."""
    return any(ch.isalnum() for ch in normalized_value) and not is_function_words(normalized_value)


def _mention_scoring_input(
    group: dict,
    *,
    name_df: int,
    selector_files: dict[str, frozenset[str]],
    neighbour_ids: frozenset[str] = frozenset(),
    attributes: dict[str, str] | None = None,
    surname_words: frozenset[str] = frozenset(),
) -> MentionScoringInput:
    """Build the scorer input for one unresolved name group (pure)."""
    name = _group_name(group)
    return MentionScoringInput(
        name=name,
        normalized_name=group["normalized_value"],
        entity_type=group["entity_type"],
        provenance=_provenance_for_group(group),
        selector_values=frozenset(selector_files),
        selector_files=selector_files,
        neighbor_entity_ids=neighbour_ids,
        attributes=attributes or {},
        name_df=max(1, name_df),
        surname_words=surname_words,
    )


def _plan(
    group: dict,
    scored: list[ScoredCandidate],
    config: EntityResolutionConfig,
    given_words: frozenset[str] = frozenset(),
) -> str:
    """Given decided candidates, what the sweep does: auto | review | provisional | left."""
    live = sorted((s for s in scored if not s.vetoed), key=lambda s: s.score, reverse=True)
    if live and live[0].band is ResolutionBand.AUTO:
        return "auto"
    if any(s.band is ResolutionBand.REVIEW for s in live):
        return "review"
    return "provisional" if _can_create(group, config, given_words) else "left"


async def _entity_name_frequency(session: AsyncSession, dataset_id: str, *, cross_dataset: bool) -> dict[str, int]:
    """`display_name_normalized -> entity count` for the scorer's term-frequency adjustment."""
    stmt = select(EntityTable.display_name_normalized, func.count()).where(EntityTable.entity_type.in_(_NAME_TYPES))
    if not cross_dataset:
        stmt = stmt.where(resolvable_in(dataset_id))
    stmt = stmt.group_by(EntityTable.display_name_normalized)
    return {name: n for name, n in (await session.execute(stmt)).all()}


async def _colocated_selector_values(session: AsyncSession, dataset_id: str) -> dict[str, dict[str, set[str]]]:
    """`name normalized_value -> {selector value it sits next to in a header -> files where it does}` (one query)."""
    nm = MentionTable.__table__.alias("nm")
    sm = MentionTable.__table__.alias("sm")
    stmt = (
        select(nm.c.normalized_value, sm.c.normalized_value, nm.c.file_id)
        .select_from(
            nm.join(
                sm,
                sm.c.file_id.is_not_distinct_from(nm.c.file_id)
                & (sm.c.mentioned_id == nm.c.mentioned_id)
                & (sm.c.field_path == nm.c.field_path),
            )
        )
        .where(
            nm.c.dataset_ids.contains([dataset_id]),
            nm.c.entity_attribute == "name",
            nm.c.entity_id.is_(None),
            nm.c.field_path.is_not(None),
            sm.c.entity_type == EntityType.SELECTOR,
            sm.c.normalized_value.is_not(None),
        )
        .distinct()
    )
    out: dict[str, dict[str, set[str]]] = {}
    for name_nv, sel_nv, file_id in (await session.execute(stmt)).all():
        files = out.setdefault(name_nv, {}).setdefault(sel_nv, set())
        if file_id:
            files.add(file_id)
    return out


_MAX_CHANGED_ENTITIES = 1000  # past this, looking up which names each could match costs more than rescoring all

_CHANGED_NAMES_SQL = """
SELECT normalized_value FROM name_group WHERE dataset_id = :ds AND date_mentions_changed > :since
UNION
-- a name in the same text or file as a mention that changed: its co-mentioned (neighbour) entities may differ
SELECT DISTINCT m.normalized_value FROM mention m
WHERE m.dataset_ids @> ARRAY[CAST(:ds AS text)] AND m.entity_id IS NULL AND m.entity_attribute = 'name'
  AND coalesce(m.file_id, m.mentioned_id) IN (
      SELECT coalesce(c.file_id, c.mentioned_id) FROM mention c
      WHERE c.dataset_ids @> ARRAY[CAST(:ds AS text)] AND c.entity_attribute = 'name' AND c.date_updated > :since
  )
"""

_NAMES_NEAR_ENTITY_NAMES_SQL = """
SELECT DISTINCT g.normalized_value FROM name_group g, unnest(CAST(:names AS text[])) c(name)
WHERE g.dataset_id = :ds
  AND ((g.normalized_value % c.name AND similarity(g.normalized_value, c.name) >= :floor)
       OR (length(g.normalized_value) >= 2 AND c.name ILIKE '%' || g.normalized_value || '%'))
"""


async def _names_to_rescore(
    session: AsyncSession,
    *,
    dataset_id: str,
    last_run: tuple[datetime, datetime],
    name_keys: dict[str, set[tuple[str, str]]],
    colocated: dict[str, dict[str, set[str]]],
    per_key_cap: int = 200,
) -> set[str] | None:
    """The names whose decision could differ from the last run's: None when everything should be rescored.

    `last_run` is when the last run with the same settings started and finished. A name is rescored when, since it
    finished, its own mentions changed or a mention in one of its files changed (its co-mentioned entities); or
    when an entity it could match changed -- edited since the run finished, or created or given / relieved of
    mentions since it started (the run's own new decisions, which names scored earlier in it couldn't see). Those
    entities are found by blocking backwards with the forward limits (shared name key, exact name, trigram or
    substring, an address it owns that the name was written next to). The run's other writes (its suggestions,
    recounts) are ignored: rescoring rewrites them every time, so counting them would never settle.
    """
    started, finished = last_run
    params = {"ds": dataset_id, "since": finished}
    changed = set((await session.execute(text(_CHANGED_NAMES_SQL), params)).scalars())
    moved_mentions = select(EntityEvidenceTable.entity_id).where(
        EntityEvidenceTable.entity_id == EntityTable.id, EntityEvidenceTable.date_mentions_changed > started
    )
    entities = (
        await session.execute(
            select(EntityTable.id, EntityTable.display_name_normalized).where(
                resolvable_in(dataset_id),
                (EntityTable.date_updated > finished) | (EntityTable.date_created > started) | moved_mentions.exists(),
            )
        )
    ).all()
    if len(entities) > _MAX_CHANGED_ENTITIES:
        logger.info(f"{len(entities):,} entities changed since the last run: rescoring every name")
        return None
    if not entities:
        return changed
    entity_ids = [entity_id for entity_id, _ in entities]
    entity_names = sorted({name for _, name in entities if name})
    changed |= {name for name in entity_names if name in name_keys}

    key = EntityNameKeyTable
    their_keys = {
        (key_type, value)
        for key_type, value in await session.execute(
            select(key.key_type, key.key).where(key.entity_id == any_(cast(entity_ids, ARRAY(String))))
        )
    }
    if their_keys:
        hot = {
            (key_type, value)
            for key_type, value in await session.execute(
                select(key.key_type, key.key)
                .where(key.key == any_(cast(sorted({value for _, value in their_keys}), ARRAY(String))))
                .group_by(key.key_type, key.key)
                .having(func.count() > per_key_cap)
            )
        }
        usable = their_keys - hot
        changed |= {name for name, keys in name_keys.items() if keys & usable}

    if entity_names:
        changed |= set(
            (
                await session.execute(
                    text(_NAMES_NEAR_ENTITY_NAMES_SQL), {**params, "names": entity_names, "floor": NAME_TRGM_FLOOR}
                )
            ).scalars()
        )

    owned = set(
        (
            await session.execute(
                select(SelectorTable.normalized_value)
                .join(EntityRelationshipTable, EntityRelationshipTable.dst_entity_id == SelectorTable.entity_id)
                .where(
                    EntityRelationshipTable.src_entity_id == any_(cast(entity_ids, ARRAY(String))),
                    EntityRelationshipTable.relationship_type == RelationshipType.HAS_SELECTOR,
                )
            )
        ).scalars()
    )
    changed |= {name for name, values in colocated.items() if owned & set(values)}
    return changed


def _group_name_keys(groups: list[dict]) -> dict[str, set[tuple[str, str]]]:
    """Each name group's blocking keys (`entity_keys`, pure CPU): `normalized_value -> {(key_type, key)}`."""
    return {group["normalized_value"]: entity_keys(_group_name(group)) for group in groups}


async def _groups_with_key_signal(session: AsyncSession, pairs_by_nv: dict[str, set[tuple[str, str]]]) -> set[str]:
    """Normalized values whose name shares at least one `entity_name_key` with an entity.

    One existence query over every group's keys, so a group with no key hit can skip candidate generation.
    """
    all_keys = {k for keys in pairs_by_nv.values() for _, k in keys}
    if not all_keys:
        return set()

    # Probe by the `key` string alone (a flat single-column IN scales; a composite
    # (key_type, key) IN of thousands of tuples blows Postgres' stack). Intersect
    # the full pair back in Python.
    keys = list(all_keys)
    hit: set[tuple[str, str]] = set()
    for start in range(0, len(keys), _KEY_PROBE_CHUNK):
        rows = (
            await session.execute(
                select(EntityNameKeyTable.key_type, EntityNameKeyTable.key)
                .where(EntityNameKeyTable.key.in_(keys[start : start + _KEY_PROBE_CHUNK]))
                .distinct()
            )
        ).all()
        hit |= {(kt, k) for kt, k in rows}
    return {nv for nv, group_pairs in pairs_by_nv.items() if group_pairs & hit}


_EMPLOYER_RELS = (RelationshipType.EMPLOYED_BY, RelationshipType.MEMBER_OF)
# a shared home address is its own feature (`shared_address`), not a shared neighbour
_NEIGHBOUR_EXCLUDE = frozenset(
    {RelationshipType.APPEARS_IN_PHOTO_WITH, RelationshipType.CO_MENTION_OF, RelationshipType.LIVES_AT}
)

_HOME_ADDRESSES_SQL = """
SELECT src_entity_id, dst_entity_id, true FROM entity_relationship
WHERE relationship_type = 'LIVES_AT' AND src_entity_id = ANY(:ids)
UNION ALL
SELECT src_entity_id, dst_entity_id, false FROM entity_relationship_candidate
WHERE relationship_type = 'LIVES_AT' AND status <> 'REJECTED' AND src_entity_id = ANY(:ids)
"""


class _CandDetail(NamedTuple):
    aliases: tuple[str, ...]
    selector_values: frozenset[str]
    neighbour_ids: frozenset[str]
    attributes: dict[str, str]
    addresses: dict[str, bool]  # home address entity -> linked (True) or only suggested


async def _candidate_details(session: AsyncSession, entity_ids: list[str]) -> dict[str, _CandDetail]:
    """`entity_id -> (aliases, has_selector values, graph neighbours, {employer})` for scored candidates."""
    if not entity_ids:
        return {}
    alias_rows = (
        await session.execute(select(EntityTable.id, EntityTable.aliases).where(any_of(EntityTable.id, entity_ids)))
    ).all()
    aliases = {eid: tuple(a or ()) for eid, a in alias_rows}

    sel_rows = (
        await session.execute(
            select(EntityRelationshipTable.src_entity_id, SelectorTable.normalized_value)
            .join(SelectorTable, SelectorTable.entity_id == EntityRelationshipTable.dst_entity_id)
            .where(
                any_of(EntityRelationshipTable.src_entity_id, entity_ids),
                EntityRelationshipTable.relationship_type == RelationshipType.HAS_SELECTOR,
            )
        )
    ).all()
    selectors: dict[str, set[str]] = {}
    for eid, value in sel_rows:
        selectors.setdefault(eid, set()).add(value)

    # graph neighbours (for co_mention_prior) + employer org (for attribute_agreement)
    edge_rows = (
        await session.execute(
            select(
                EntityRelationshipTable.src_entity_id,
                EntityRelationshipTable.dst_entity_id,
                EntityRelationshipTable.relationship_type,
            ).where(
                any_of(EntityRelationshipTable.src_entity_id, entity_ids)
                | any_of(EntityRelationshipTable.dst_entity_id, entity_ids)
            )
        )
    ).all()
    neighbours: dict[str, set[str]] = {}
    employer: dict[str, str] = {}
    ids = set(entity_ids)
    for src, dst, rel in edge_rows:
        if rel in _NEIGHBOUR_EXCLUDE:
            continue
        if src in ids:
            neighbours.setdefault(src, set()).add(dst)
            if rel in _EMPLOYER_RELS:
                employer.setdefault(src, dst)
        if dst in ids:
            neighbours.setdefault(dst, set()).add(src)

    # DOB / nationality: the person record, then what records already attached to the entity assert.
    record_attrs = await _record_attributes(session, lambda nm: any_of(nm.c.entity_id, entity_ids))
    dob_rows = (
        await session.execute(
            select(EntityTable.id, PersonTable.date_of_birth)
            .join(PersonTable, PersonTable.id == EntityTable.person_id)
            .where(any_of(EntityTable.id, entity_ids), PersonTable.date_of_birth.is_not(None))
        )
    ).all()
    dob = {eid: value.isoformat() for eid, value in dob_rows}
    addresses: dict[str, dict[str, bool]] = defaultdict(dict)
    for eid, address_id, linked in await session.execute(
        text(_HOME_ADDRESSES_SQL).bindparams(bindparam("ids", type_=ARRAY(String))), {"ids": list(entity_ids)}
    ):
        addresses[eid][address_id] = addresses[eid].get(address_id, False) or linked

    def attributes(eid: str) -> dict[str, str]:
        out = _settled(record_attrs.get(eid))
        if eid in dob:
            out["date_of_birth"] = dob[eid]
        if eid in employer:
            out["employer"] = employer[eid]
        return out

    return {
        eid: _CandDetail(
            aliases=aliases.get(eid, ()),
            selector_values=frozenset(selectors.get(eid, set())),
            neighbour_ids=frozenset(neighbours.get(eid, set())),
            attributes=attributes(eid),
            addresses=addresses.get(eid, {}),
        )
        for eid in entity_ids
    }


_NEIGHBOUR_SAMPLE = 50
_NEIGHBOUR_LIMIT = 50
_FACES_COMPARED = 20

_FACE_SIMILARITY_SQL = """
WITH own AS (
    SELECT embedding FROM face
    WHERE person_id = :entity_id AND date_rejected IS NULL AND embedding IS NOT NULL
    ORDER BY quality_score DESC NULLS LAST LIMIT :per_side
)
SELECT c.id, max(1 - (o.embedding <=> f.embedding)) AS similarity
FROM unnest(CAST(:candidate_ids AS varchar[])) AS c(id)
CROSS JOIN LATERAL (
    SELECT embedding FROM face
    WHERE person_id = c.id AND date_rejected IS NULL AND embedding IS NOT NULL
    ORDER BY quality_score DESC NULLS LAST LIMIT :per_side
) f
CROSS JOIN own o
GROUP BY c.id
"""


async def _face_similarity(session: AsyncSession, entity_id: str, candidate_ids: list[str]) -> dict[str, float]:
    """Best cosine between this person's faces and each candidate's (best-quality 20 a side); absent without faces."""
    if not candidate_ids:
        return {}
    rows = await session.execute(
        text(_FACE_SIMILARITY_SQL),
        {"entity_id": entity_id, "candidate_ids": candidate_ids, "per_side": _FACES_COMPARED},
    )
    return {candidate_id: float(similarity) for candidate_id, similarity in rows}


# Built once: an alias makes a proxy for every `mention` column, ~1/4 of resolution's Python time when per unit.
_NAME_MENTION = MentionTable.__table__.alias("nm")
_ATTRIBUTE_MENTION = MentionTable.__table__.alias("am")
_DST_MENTION = MentionTable.__table__.alias("dm")


async def _group_neighbours(session: AsyncSession, mention_ids: list[str]) -> frozenset[str]:
    """Resolved name-entity ids co-mentioned in the same files as this name group (`_groups_neighbours`)."""
    return (await _groups_neighbours(session, {"": mention_ids})).get("", frozenset())


async def _groups_neighbours(session: AsyncSession, mention_ids: dict[str, list[str]]) -> dict[str, frozenset[str]]:
    """Per name group: the 50 resolved name entities most often co-mentioned in its files (one query for all).

    Samples each group's first `_NEIGHBOUR_SAMPLE` mentions: joining every file of a
    3,000-mention name took ~400 ms a group. Counted and cut in SQL (a chunk's pairs run to hundreds of
    thousands, which held the one Python process up); ties break by id, so the pick never depends on the plan.
    """
    owner = {mid: key for key, ids in mention_ids.items() for mid in ids[:_NEIGHBOUR_SAMPLE]}
    if not owner:
        return {}
    rows = await session.execute(
        text(_NEIGHBOURS_SQL), {"ids": list(owner), "keys": list(owner.values()), "most": _NEIGHBOUR_LIMIT}
    )
    found: dict[str, set[str]] = defaultdict(set)
    for key, entity_id in rows.tuples():
        found[key].add(entity_id)
    return {key: frozenset(ids) for key, ids in found.items()}


_NEIGHBOURS_SQL = """
WITH owner AS (SELECT * FROM unnest(CAST(:ids AS text[]), CAST(:keys AS text[])) AS o(id, key)),
pairs AS (
    SELECT DISTINCT owner.key, m1.id, m2.entity_id
    FROM owner JOIN mention m1 ON m1.id = owner.id
    JOIN mention m2 ON m2.mentioned_id = m1.mentioned_id AND m2.file_id IS NOT DISTINCT FROM m1.file_id
    WHERE m2.entity_id IS NOT NULL AND m2.entity_attribute = 'name'
),
ranked AS (
    SELECT key, entity_id,
           row_number() OVER (PARTITION BY key ORDER BY count(*) DESC, entity_id COLLATE "C") AS rank
    FROM pairs GROUP BY key, entity_id
)
SELECT key, entity_id FROM ranked WHERE rank <= :most
"""


_RECORD_ATTRIBUTES = ("date_of_birth", "nationality", "place_of_birth")


async def _record_attributes(
    session: AsyncSession,
    name_mention_filter,  # noqa: ANN001
    *,
    by_mention: bool = False,
) -> dict[str, dict[str, Counter]]:
    """DOB / nationality / place of birth asserted in the same structured record as some names (a row, a card).

    `name_mention_filter` selects the name mentions; their record is `(file_id, mentioned_id, field_path)`.
    Returns `key -> attribute -> Counter(value)`, where key is the name mention's `entity_id` or `id`
    (its `id` with ``by_mention``).
    """
    names, attrs = _NAME_MENTION, _ATTRIBUTE_MENTION
    key = names.c.id if by_mention else func.coalesce(names.c.entity_id, names.c.id)
    rows = await session.execute(
        select(key, attrs.c.entity_attribute, attrs.c.normalized_value)
        .select_from(
            names.join(
                attrs,
                (attrs.c.file_id == names.c.file_id)
                & (attrs.c.mentioned_id == names.c.mentioned_id)
                & (attrs.c.field_path == names.c.field_path),
            )
        )
        .where(
            name_mention_filter(names),
            names.c.mentioned_type == MentionedType.STRUCTURED_FIELD,
            attrs.c.entity_attribute.in_(_RECORD_ATTRIBUTES),
            attrs.c.normalized_value.is_not(None),
        )
    )
    out: dict[str, dict[str, Counter]] = {}
    for key, attribute, value in rows.all():
        out.setdefault(key, {}).setdefault(attribute, Counter())[value] += 1
    return out


def _settled(values: dict[str, Counter] | None) -> dict[str, str]:
    """One value per attribute, only when the evidence agrees (two DOBs on one name group decide nothing)."""
    return {attr: next(iter(counter)) for attr, counter in (values or {}).items() if len(counter) == 1}


async def _groups_attributes(session: AsyncSession, mention_ids: dict[str, list[str]]) -> dict[str, dict[str, str]]:
    """Per name group: the DOB / nationality / place of birth its own records assert, if consistent (one query)."""
    owner = {mid: key for key, ids in mention_ids.items() for mid in ids}
    if not owner:
        return {}
    found = await _record_attributes(
        session, lambda nm: nm.c.id == any_(cast(list(owner), ARRAY(String))), by_mention=True
    )
    merged: dict[str, dict[str, Counter]] = defaultdict(dict)
    for mention_id, per_mention in found.items():
        for attr, counter in per_mention.items():
            merged[owner[mention_id]].setdefault(attr, Counter()).update(counter)
    return {key: settled for key, values in merged.items() if (settled := _settled(values))}


async def _groups_employer(session: AsyncSession, mention_ids: dict[str, list[str]]) -> dict[str, str]:
    """Per name group: the org an extractor tied it to in a signature (`employed_by`/`member_of`), once resolved."""
    owner = {mid: key for key, ids in mention_ids.items() for mid in ids}
    if not owner:
        return {}
    rows = await session.execute(
        select(MentionRelationshipTable.src_mention_id, _DST_MENTION.c.entity_id)
        .select_from(
            MentionRelationshipTable.__table__.join(
                _DST_MENTION, _DST_MENTION.c.id == MentionRelationshipTable.dst_mention_id
            )
        )
        .where(
            MentionRelationshipTable.src_mention_id == any_(cast(list(owner), ARRAY(String))),
            MentionRelationshipTable.relationship_type.in_(_EMPLOYER_RELS),
            _DST_MENTION.c.entity_id.is_not(None),
        )
    )
    out: dict[str, str] = {}
    for mention_id, entity_id in rows.all():
        out.setdefault(owner[mention_id], entity_id)
    return out


async def _canonical_ids(session: AsyncSession, entity_ids: set[str]) -> set[str]:
    """Which of these entities are canonical (verified, not auto-created)."""
    if not entity_ids:
        return set()
    rows = await session.execute(
        select(EntityTable.id).where(
            EntityTable.id == any_(cast(sorted(entity_ids), ARRAY(String))), is_canonical_entity()
        )
    )
    return set(rows.scalars())


def _drop_provisional(
    scored: list[ScoredCandidate], config: EntityResolutionConfig, *, canonical: set[str]
) -> list[ScoredCandidate]:
    """Drop provisional-entity candidates when a canonical one is in play (review band or better).

    Otherwise the queue offers `T F Wexley (provisional)` beside `Theodore Wexley` for
    the same name -- that duplication belongs to `dedupe-entities`, not this card.
    A group whose only credible match is provisional keeps it.
    """
    in_play = (ResolutionBand.AUTO, ResolutionBand.REVIEW)
    if all(s.entity_id in canonical for s in scored) or not any(
        s.entity_id in canonical and not s.vetoed and s.band in in_play for s in scored
    ):
        return scored
    kept = [s for s in scored if s.entity_id in canonical]
    decide(kept, config)
    return kept


class _NameRun(NamedTuple):
    """What every name unit of one run shares (computed once by `resolve_entities_workflow`)."""

    config: EntityResolutionConfig
    dataset_id: str
    name_df: dict[str, int]
    colocated: dict[str, dict[str, set[str]]]
    key_signal: set[str]
    surname_words: frozenset[str]
    given_words: frozenset[str]


class _Decision(NamedTuple):
    plan: str
    scored: list[ScoredCandidate]
    live: list[ScoredCandidate]
    top: ScoredCandidate | None
    rule: str | None


async def _resolve_groups(session: AsyncSession, groups: list[dict], *, run: _NameRun) -> Counter:
    """Block -> score -> decide -> emit for a chunk of unresolved name groups: one query per kind, one commit.

    A group that can become an entity (`_can_create`) is scored against verified (non-provisional) entities only,
    so an auto-created entity made earlier -- in this run or a previous one -- never stops another from being
    created; the pair becomes a merge suggestion in the entities step instead, whichever arrived first.
    """
    config, dataset_id = run.config, run.dataset_id
    units = {group["normalized_value"]: group for group in groups}
    selector_files = {
        key: {value: frozenset(files) for value, files in run.colocated.get(key, {}).items()} for key in units
    }
    # Skip the candidate queries for a group with no signal at all -- no `entity_name_key` hit, no
    # header-colocated selector, no same-name entity. (Most one-off newsletter senders in a large mailbox.)
    signalled = {
        key: group["mention_ids"]
        for key, group in units.items()
        if key in run.key_signal or selector_files[key] or run.name_df.get(key, 0)
    }
    neighbours = await _groups_neighbours(session, signalled)
    employers = await _groups_employer(session, signalled)
    attributes = await _groups_attributes(session, signalled)
    inputs: dict[str, MentionScoringInput] = {}
    for key, group in units.items():
        found = dict(attributes.get(key, {}))
        if employer := employers.get(key):
            found["employer"] = employer
        inputs[key] = _mention_scoring_input(
            group,
            name_df=run.name_df.get(key, 0),
            selector_files=selector_files[key],
            neighbour_ids=neighbours.get(key, frozenset()),
            attributes=found or None,
            surname_words=run.surname_words,
        )

    candidates = await PostgresEntityRepository(session=session).get_resolution_candidates_many(
        {
            key: CandidateRequest(
                name=inputs[key].name,
                normalized_value=key,
                entity_type=units[key]["entity_type"],
                selector_values=list(selector_files[key]) or None,
            )
            for key in signalled
        },
        dataset_id=dataset_id,
        cross_dataset=config.cross_dataset,
        limit=config.candidate_limit,
    )
    canonical = await _canonical_ids(session, {c.entity.id for found in candidates.values() for c in found})
    for key, found in candidates.items():
        if _can_create(units[key], config, run.given_words):
            candidates[key] = [c for c in found if c.entity.id in canonical]
    detail = await _candidate_details(session, sorted({c.entity.id for found in candidates.values() for c in found}))

    decisions: dict[str, _Decision] = {}
    ruled_names: dict[str, tuple[ScoredCandidate, str]] = {}
    for key, group in units.items():
        scored = [_score(inputs[key], c, detail.get(c.entity.id), config) for c in candidates.get(key, [])]
        if scored:
            decide(scored, config)
            scored = _drop_provisional(scored, config, canonical=canonical)
        plan = _plan(group, scored, config, run.given_words)
        live = sorted((s for s in scored if not s.vetoed), key=lambda s: s.score, reverse=True)
        decisions[key] = _Decision(plan, scored, live, live[0] if live else None, None)
        if plan != "auto" and live:
            names = {c.entity.id: c.entity.display_name or "" for c in candidates[key]}
            ruled = [
                (sc, found)
                for sc in live
                if (found := merge_rule(inputs[key].name, names[sc.entity_id], entity_type=group["entity_type"], sc=sc))
            ]
            if len(ruled) == 1:
                ruled_names[key] = ruled[0]
    ematch_repo = PostgresEntityMatchRepository(session=session)
    rejected = await ematch_repo.rejected_merge_targets_many(
        dataset_id=dataset_id, normalized_names=sorted(ruled_names)
    )
    for key, (sc, rule) in ruled_names.items():
        if sc.entity_id not in rejected.get(key, set()):
            decisions[key] = decisions[key]._replace(plan="auto", top=sc, rule=rule)

    return await _emit_decisions(session, units, decisions, inputs=inputs, run=run, ematch_repo=ematch_repo)


async def _emit_decisions(
    session: AsyncSession,
    units: dict[str, dict],
    decisions: dict[str, "_Decision"],
    *,
    inputs: dict[str, MentionScoringInput],
    run: _NameRun,
    ematch_repo: PostgresEntityMatchRepository,
) -> Counter:
    """Write a chunk's decisions in one commit; then create its auto-created entities one at a time.

    Stale group rows a prior run wrote but this run no longer proposes are dropped -- only for groups that
    had candidates this pass (a no-signal group never had rows); the entities written now are kept.
    """
    config, dataset_id = run.config, run.dataset_id
    mention_repo = PostgresMentionRepository(session=session)
    out: Counter = Counter()
    keep: dict[str, set[str]] = {}
    to_create: list[str] = []
    attaches: list[tuple[str, str]] = []
    confirmed: list[EntityMatchCreate] = []
    proposals: list[EntityMatchCreate] = []
    for key, d in decisions.items():
        group = units[key]
        runner_up = d.live[1].score if len(d.live) > 1 else None
        if d.plan == "auto" and d.top is not None:
            attaches += [(mention_id, d.top.entity_id) for mention_id in group["mention_ids"]]
            match = _group_match(
                group, d.top, dataset_id=dataset_id, considered=len(d.live), runner_up=runner_up, config=config
            )
            if d.rule and match.explanation is not None:
                explanation = match.explanation.model_copy(update={"band": ResolutionBand.AUTO, "auto_rule": d.rule})
                match = match.model_copy(update={"explanation": explanation})
                out["names_attached_by_rule"] += 1
            confirmed.append(match)
            kept = {d.top.entity_id}
            out["names_auto_resolved"] += 1
        elif d.plan == "review":
            proposed = [s for s in d.live if s.band is ResolutionBand.REVIEW][:_REVIEW_ROWS_PER_GROUP]
            proposals += [
                _group_match(
                    group, sc, dataset_id=dataset_id, considered=len(d.live), runner_up=runner_up, config=config
                )
                for sc in proposed
            ]
            kept = {s.entity_id for s in proposed}
            out["names_in_review"] += 1
        elif d.plan == "provisional":
            to_create.append(key)
            continue
        else:
            kept = set()
            out["names_left_for_review"] += 1
        if d.scored:
            keep[key] = kept
    out["mentions_attached"] += await mention_repo.attach_pairs(attaches)
    await ematch_repo.create_name_group_matches(confirmed, confirmed=True)
    await ematch_repo.create_name_group_matches(proposals)
    await ematch_repo.prune_name_groups_pending(dataset_id=dataset_id, keep=keep)
    await session.commit()

    # each new entity commits with its mentions: a failure leaves neither, and a re-run retries the name
    entity_repo = PostgresEntityRepository(session=session)
    for key in to_create:
        try:
            entity = await entity_repo.create_entity(
                EntityCreate(
                    dataset_ids=[dataset_id],
                    entity_type=units[key]["entity_type"],
                    display_name=inputs[key].name,
                    source=EntitySource.EXTRACTION,
                )
            )
            out["mentions_attached"] += await mention_repo.attach_many(units[key]["mention_ids"], entity.id)
            if decisions[key].scored:
                await ematch_repo.prune_name_group_pending(
                    dataset_id=dataset_id, normalized_value=key, keep_entity_ids=set()
                )
            await session.commit()
            out["entities_created"] += 1
        except Exception as exc:  # noqa: BLE001 -- one bad name shouldn't fail the sweep; a re-run retries it
            await session.rollback()
            logger.warning(f"resolve {key!r} failed: {exc}")
    return out


async def _resolve_chunk(session: AsyncSession, groups: list[dict], *, run: _NameRun) -> Counter:
    """`_resolve_groups`, redone name by name (each on its own session) when the chunk fails as a whole."""
    try:
        return await _resolve_groups(session, groups, run=run)
    except Exception as exc:  # noqa: BLE001 -- isolate the bad name instead of losing the chunk
        await session.rollback()
        if len(groups) == 1:
            raise
        logger.warning(f"resolve chunk from {groups[0]['normalized_value']!r} failed ({exc}); retrying name by name")
        totals: Counter = Counter()
        for group in groups:
            totals += await _isolated(
                engine_of(session), group["normalized_value"], _resolve_groups_one, group, run=run
            )
        return totals


async def _resolve_groups_one(session: AsyncSession, group: dict, *, run: _NameRun) -> Counter:
    return await _resolve_groups(session, [group], run=run)


def _score(
    mi: MentionScoringInput, c: ResolutionCandidate, d: "_CandDetail | None", config: EntityResolutionConfig
) -> ScoredCandidate:
    """Score one blocked candidate against a name group (pure)."""
    return score_candidate(
        mi,
        CandidateScoringInput(
            entity_id=c.entity.id,
            entity_type=c.entity.entity_type,
            display_name=c.entity.display_name or "",
            aliases=d.aliases if d else (),
            selector_values=d.selector_values if d else frozenset(),
            neighbor_entity_ids=d.neighbour_ids if d else frozenset(),
            attributes=d.attributes if d else {},
            trigram_score=c.trigram_score,
            blocked_by=tuple(c.blocked_by),
        ),
        config,
    )


def _group_match(
    group: dict,
    sc: ScoredCandidate,
    *,
    dataset_id: str,
    considered: int,
    runner_up: float | None,
    config: EntityResolutionConfig,
) -> EntityMatchCreate:
    return EntityMatchCreate(
        dataset_id=dataset_id,
        entity_id=sc.entity_id,
        mention_id=None,
        normalized_value=group["normalized_value"],
        mention_count=len(group["mention_ids"]),
        similarity_score=sc.score,
        match_method=sc.match_method,
        explanation=build_explanation(sc, candidates_considered=considered, runner_up_score=runner_up, config=config),
    )


_RECONCILE_SQL = """
WITH winner AS (
    SELECT DISTINCT ON (normalized_value) normalized_value, entity_id
    FROM mention
    WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND entity_attribute = 'name'
      AND entity_id IS NOT NULL AND normalized_value IS NOT NULL
    GROUP BY normalized_value, entity_id
    ORDER BY normalized_value, count(*) DESC
),
still_open AS (
    SELECT DISTINCT normalized_value FROM mention
    WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND entity_attribute = 'name'
      AND entity_id IS NULL AND normalized_value IS NOT NULL
)
UPDATE entity_match em
SET status = CASE WHEN em.entity_id = w.entity_id THEN 'CONFIRMED' ELSE 'REJECTED' END,
    reviewed_at = now(),
    decision_source = 'reconcile',
    explanation = CASE
        WHEN em.entity_id = w.entity_id AND em.explanation IS NOT NULL
        THEN jsonb_set(em.explanation, '{band}', '"auto"')
        ELSE em.explanation
    END
FROM winner w
WHERE em.dataset_id = :ds AND em.mention_id IS NULL AND em.normalized_value IS NOT NULL
  AND em.status = 'PENDING' AND em.reviewed_by IS NULL
  AND em.normalized_value = w.normalized_value
  AND em.normalized_value NOT IN (SELECT normalized_value FROM still_open)
"""


async def reconcile_resolved_name_groups(session: AsyncSession, dataset_id: str) -> int:
    """Close group-level `entity_match` rows whose name group is now fully resolved.

    A name that auto-resolved in an earlier pass no longer appears in
    `unresolved_name_groups`, so a stale `pending` row for it never gets
    revisited. This marks the row `confirmed` if it points at the entity the
    mentions actually resolved to, else `rejected`. Analyst decisions untouched.
    """
    result = await session.execute(text(_RECONCILE_SQL), {"ds": dataset_id})
    await session.commit()
    return affected_rows(result)


_APPLY_CONFIRMED_SQL = """
WITH decided AS (
    SELECT em.normalized_value, e.entity_type, min(em.entity_id) AS entity_id
    FROM entity_match em JOIN entity e ON e.id = em.entity_id
    WHERE em.dataset_id = :ds AND em.mention_id IS NULL AND em.provisional_entity_id IS NULL
      AND em.normalized_value IS NOT NULL AND em.status = 'CONFIRMED'
    GROUP BY em.normalized_value, e.entity_type
    HAVING count(DISTINCT em.entity_id) = 1
)
UPDATE mention m
SET entity_id = d.entity_id
FROM decided d
-- `= ANY`, not `@>`: per decided name, `@>` ANDs in the GIN index of every unresolved mention of the dataset
WHERE CAST(:ds AS text) = ANY(m.dataset_ids) AND m.entity_id IS NULL AND m.entity_attribute = 'name'
  AND m.normalized_value = d.normalized_value
  AND (m.entity_type IS NULL OR m.entity_type = d.entity_type)
  AND NOT (m.normalized_value = ANY(:shared))
"""


async def _apply_confirmed_name_groups(
    session: AsyncSession, dataset_id: str, *, shared_given: frozenset[str] = frozenset()
) -> int:
    """Attach unresolved name mentions to the entity their name group was already confirmed to.

    Group-level decisions are keyed by name, not mention, so they outlive a
    re-extraction (`reset-entities` / a new extractor run) -- without this the
    fresh mentions would sit unresolved, or be re-queued, despite an analyst
    (or an earlier auto pass) having already decided them. A name confirmed to
    more than one same-typed entity is ambiguous and left to normal scoring. So is a one-word name
    that is several people's given name (`shared_given`): `Daniel` confirmed as Daniel Park once
    must not claim every later `Daniel`, which may be Daniel Smith.
    """
    result = await session.execute(text(_APPLY_CONFIRMED_SQL), {"ds": dataset_id, "shared": sorted(shared_given)})
    await session.commit()
    return affected_rows(result)


class StepReporter(Protocol):
    """The run's live progress, told as each step advances."""

    async def __call__(self, step: str, done: int, total: int, *, detail: str | None = None) -> None:
        """`step` has `done` of `total` units; `detail` names the part now running."""
        ...


async def _no_report(step: str, done: int, total: int, *, detail: str | None = None) -> None:
    return None


class _EntityRow(NamedTuple):
    id: str
    entity_type: EntityType
    display_name: str
    key: str
    is_canonical: bool
    mentions: int
    date_created: datetime


async def _entity_units(session: AsyncSession, dataset_id: str) -> dict[str, list[_EntityRow]]:
    """`name key -> person/organization entities whose display name has it` (with mention counts)."""
    counts = (
        select(MentionTable.entity_id, func.count().label("n"))
        .where(MentionTable.dataset_ids.contains([dataset_id]), MentionTable.entity_id.is_not(None))
        .group_by(MentionTable.entity_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            EntityTable.id,
            EntityTable.entity_type,
            EntityTable.display_name,
            EntityTable.display_name_normalized,
            is_canonical_entity().label("canonical"),
            func.coalesce(counts.c.n, 0).label("n"),
            EntityTable.date_created,
        )
        .outerjoin(counts, counts.c.entity_id == EntityTable.id)
        .where(EntityTable.dataset_ids.contains([dataset_id]), EntityTable.entity_type.in_(_NAME_TYPES))
    )
    units: dict[str, list[_EntityRow]] = {}
    for r in rows:
        units.setdefault(r.display_name_normalized, []).append(
            _EntityRow(
                r.id, r.entity_type, r.display_name, r.display_name_normalized, bool(r.canonical), r.n, r.date_created
            )
        )
    return units


class _NameTags(NamedTuple):
    """NER's tags over every name mention of one name key, resolved or not."""

    key: str
    spellings: list[str]
    """Distinct surface forms, most common first."""
    person: int
    organization: int


async def _name_tags(session: AsyncSession, dataset_id: str) -> list[_NameTags]:
    rows = await session.execute(
        text(
            "SELECT normalized_value, array_agg(surface_text ORDER BY n DESC), sum(p)::int, sum(o)::int FROM ("
            " SELECT normalized_value, surface_text, count(*) n, count(*) FILTER (WHERE entity_type = 'PERSON') p,"
            " count(*) FILTER (WHERE entity_type = 'ORGANIZATION') o FROM mention"
            " WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND entity_attribute = 'name' AND normalized_value IS NOT NULL GROUP BY 1, 2"
            ") s GROUP BY 1"
        ),
        {"ds": dataset_id},
    )
    return [_NameTags(key, list(spellings), person, organization) for key, spellings, person, organization in rows]


def _person_spellings(tags: list[_NameTags]) -> list[str]:
    """The usual spelling of each name NER calls a person, the only names given names are learned from.

    Untyped names (email-header display names) and auto-created entities stay out: `Best Buy` as a
    sender would make `best` a given name, which would then call `Best Buy` a person.
    """
    return [t.spellings[0] for t in tags if t.person and t.person >= 2 * t.organization]


_SURE_PERSON_RATIO = 20
"""Person tags per organization tag (at least this many in all) that outweigh a legal form in the name."""


def _decide_name_type(
    key: str,
    *,
    person: int,
    organization: int,
    settled: EntityType | None,
    given_names: frozenset[str],
    spellings: list[str] | None = None,
) -> EntityType | None:
    """One type for every mention of a name, whatever order they arrive in (None: leave it to an analyst).

    A type an analyst settled wins; then a legal form in any spelling (`Acme, Inc` -- the key drops
    it) says organization, unless NER overwhelmingly tagged the name a person (one stray `Greg Wexley Inc`,
    or `Greg Wexley/Corp/Acme` in an old mail system's addresses); a known given name beside another word (`Yoshua Bengio`, `Kevin Oduya`)
    says person when NER tagged it a person at least once (`Rowan University` never is); otherwise
    NER's tags over all the name's mentions decide when one type has at least twice the other.
    """
    if settled is not None:
        return settled
    if not person and not organization:
        return None
    is_surely_person = person >= _SURE_PERSON_RATIO * max(organization, 1)
    if not is_surely_person and any(has_legal_form(name) for name in [key, *(spellings or [])]):
        return EntityType.ORGANIZATION
    words = key.split()
    if person and 2 <= len(words) <= 4 and {_word(words[0]), _word(words[-1])} & given_names:
        return EntityType.PERSON
    if person >= 2 * organization:
        return EntityType.PERSON
    if organization >= 2 * person:
        return EntityType.ORGANIZATION
    return None


async def _name_types(
    session: AsyncSession, dataset_id: str, tags: list[_NameTags], given_names: frozenset[str]
) -> tuple[dict[str, EntityType], frozenset[str]]:
    """`(name key -> decided type, keys whose NER tags are split too evenly to decide)` over all of a dataset's names."""
    settled: dict[str, set[EntityType]] = defaultdict(set)
    for key, entity_type in await session.execute(
        select(EntityTable.display_name_normalized, EntityTable.entity_type).where(
            EntityTable.dataset_ids.contains([dataset_id]),
            EntityTable.is_verified | EntityTable.is_type_set,
            EntityTable.entity_type.in_(_NAME_TYPES),
        )
    ):
        settled[key].add(entity_type)
    decided: dict[str, EntityType] = {}
    split: set[str] = set()
    for key, spellings, person, organization in tags:
        only = settled.get(key)
        entity_type = _decide_name_type(
            key,
            person=person,
            organization=organization,
            settled=next(iter(only)) if only and len(only) == 1 else None,
            given_names=given_names,
            spellings=spellings,
        )
        if entity_type is not None:
            decided[key] = entity_type
        elif person and organization:
            split.add(key)
    return decided, frozenset(split)


async def _dissolve_wrong_type_entities(session: AsyncSession, dataset_id: str, decided: dict[str, EntityType]) -> int:
    """Delete auto-created entities whose name was decided to be the other type (`Yoshua Bengio` the organization).

    Their mentions go back to unresolved and attach to the right-typed entity in this run. Verified,
    analyst-named and analyst-typed entities are never touched.
    """
    rows = await session.execute(
        select(EntityTable.id, EntityTable.display_name_normalized, EntityTable.entity_type).where(
            EntityTable.dataset_ids == [dataset_id],
            EntityTable.entity_type.in_(_NAME_TYPES),
            EntityTable.is_provisional.is_(True),
            EntityTable.is_verified.is_(False),
            EntityTable.is_display_name_set.is_(False),
            EntityTable.is_type_set.is_(False),
        )
    )
    return await _delete_entities(
        session, [eid for eid, key, entity_type in rows if decided.get(key, entity_type) != entity_type]
    )


async def _delete_entities(session: AsyncSession, ids: list[str]) -> int:
    if ids:
        await session.execute(delete(EntityTable).where(any_of(EntityTable.id, ids)))
        await PostgresTagRepository(session).delete_for_targets(target_type=TagTargetType.ENTITY, target_ids=ids)
    await session.commit()
    return len(ids)


async def _person_names(session: AsyncSession, dataset_id: str) -> list[str]:
    """Display names of the dataset's canonical person entities (an auto-created one may be `Best Buy`)."""
    rows = await session.execute(
        select(EntityTable.display_name).where(
            EntityTable.entity_type == EntityType.PERSON,
            is_canonical_entity(),
            EntityTable.dataset_ids.contains([dataset_id]),
        )
    )
    return [name for name in rows.scalars() if name]


async def _dissolve_given_name_entities(session: AsyncSession, dataset_id: str, given_words: frozenset[str]) -> int:
    """Delete auto-created one-word person / organization entities whose word has become someone's given name.

    `Daniel` got an entity before any `Daniel …` arrived; now it could be several people, so its
    mentions go back to unresolved (and to in-document linking) -- the same place a single run over
    all the data would have put them. Verified entities and analyst-named ones are never touched.
    """
    rows = await session.execute(
        select(EntityTable.id, EntityTable.display_name_normalized).where(
            EntityTable.dataset_ids == [dataset_id],
            EntityTable.entity_type.in_(_NAME_TYPES),
            EntityTable.is_provisional.is_(True),
            EntityTable.is_verified.is_(False),
            EntityTable.is_display_name_set.is_(False),
            func.strpos(EntityTable.display_name_normalized, " ") == 0,
        )
    )
    return await _delete_entities(session, [eid for eid, key in rows if _word(key) in given_words])


def _keeper(rows: list[_EntityRow]) -> _EntityRow:
    """The entity a unit settles on: a verified one first, then the one with most mentions, then by name."""
    return min(rows, key=lambda r: (not r.is_canonical, -r.mentions, r.display_name, r.id))


def _same_name_explanation(detail: str) -> dict:
    return ResolutionExplanation(
        score=0.99,
        band=ResolutionBand.REVIEW,
        features=[
            ResolutionFeature(name="name_exact", level=FeatureLevel.EXACT, weight=0.0, contribution=0.0, detail=detail)
        ],
    ).model_dump(mode="json")


async def _settle_same_names(
    session: AsyncSession,
    *,
    dataset_id: str,
    entity_units: dict[str, list[_EntityRow]],
    groups_by_key: dict[str, dict],
    report: StepReporter,
) -> Counter:
    """Decide what one name already settles, before any scoring.

    An auto-created entity is defined by its name -- nobody has said otherwise -- so in a unit
    (one name key) auto-created entities of the keeper's type fold into it, and the unit's
    unresolved names attach to an auto-created keeper when their type agrees. A verified
    entity is defined by its identity, so its same-name mentions are scored, never assumed.
    Same name but another type (`Corvana` the person vs the organization) is asked on the card.
    """
    out: Counter = Counter()
    mention_repo = PostgresMentionRepository(session=session)
    ematch_repo = PostgresEntityMatchRepository(session=session)
    attaches: list[tuple[str, str]] = []  # written together every 200 units: one statement fires the triggers once
    total = len(entity_units)
    for done, (key, rows) in enumerate(entity_units.items(), start=1):
        keeper = _keeper(rows)
        # one head per type: the keeper for its own type, else that type's biggest entity
        heads: dict[EntityType, _EntityRow] = {}
        for entity_type in dict.fromkeys(r.entity_type for r in rows):
            same = [r for r in rows if r.entity_type == entity_type]
            head = keeper if entity_type == keeper.entity_type else _keeper(same)
            heads[entity_type] = head
            for row in same:
                if row is not head and not row.is_canonical:
                    await fold_entity(session, source_id=row.id, target_id=head.id)
                    out["entities_folded"] += 1
        apart = [head for head in heads.values() if head is not keeper]
        for row in apart:
            await ematch_repo.create_merge_match(
                EntityMatchCreate(
                    dataset_id=dataset_id,
                    entity_id=keeper.id,
                    provisional_entity_id=row.id,
                    similarity_score=0.99,
                    match_method=EntityMatchMethod.NAME_EXACT,
                    explanation=_same_name_explanation(
                        f"same name, {row.entity_type.value} vs {keeper.entity_type.value}"
                    ),
                )
            )
            await session.commit()
            out["same_name_proposed"] += 1
        group = groups_by_key.get(key)
        # names attach to the auto-created entity of their own type; untyped ones only when one type is in play
        target = heads.get(group["entity_type"]) if group and group["entity_type"] else (keeper if not apart else None)
        if group and target is not None and not target.is_canonical:
            attaches += [(mention_id, target.id) for mention_id in group["mention_ids"]]
            out["names_attached"] += 1
            del groups_by_key[key]
        entity_units[key] = [keeper, *apart]
        if done % 200 == 0 or done == total:
            out["mentions_attached"] += await mention_repo.attach_pairs(attaches)
            attaches = []
            await session.commit()
            await report("same_names", done, total)
    return out


# a document = one text: its spans, and the header names of every copy holding it
_SHORT_NAME_SQL = """
WITH short AS (
    SELECT m.id, coalesce(f.text_id, m.mentioned_id) AS doc_id, m.surface_text, m.normalized_value, m.entity_id
    FROM mention m
    LEFT JOIN file f ON f.id = m.file_id
    LEFT JOIN entity e ON e.id = m.entity_id
    WHERE m.dataset_ids @> ARRAY[CAST(:ds AS text)] AND m.entity_attribute = 'name'
      AND (m.entity_type IS NULL OR m.entity_type = 'PERSON')
      AND position(' ' IN m.normalized_value) = 0 AND length(m.normalized_value) > 1
      AND (m.entity_id IS NULL OR (
            e.entity_type = 'PERSON' AND e.is_provisional AND position(' ' IN e.display_name_normalized) = 0))
),
fuller AS (
    SELECT DISTINCT coalesce(f.text_id, m.mentioned_id) AS doc_id, m.surface_text, m.entity_id
    FROM mention m JOIN entity e ON e.id = m.entity_id
    LEFT JOIN file f ON f.id = m.file_id
    WHERE m.dataset_ids @> ARRAY[CAST(:ds AS text)] AND m.entity_attribute = 'name' AND e.entity_type = 'PERSON'
      AND position(' ' IN m.normalized_value) > 0
      AND coalesce(f.text_id, m.mentioned_id) IN (SELECT doc_id FROM short)
)
SELECT 'short' AS kind, id, doc_id, surface_text, entity_id FROM short
UNION ALL
SELECT 'fuller', NULL, doc_id, surface_text, entity_id FROM fuller
"""


# `wexley213 <wexley213@…>`: a header name that is its own address's local part is that address's owner
_HANDLE_OWNER_SQL = """
SELECT n.id, min(r.src_entity_id) AS owner_id
FROM mention n
JOIN mention a ON a.file_id = n.file_id AND a.field_path = n.field_path
  AND a.extractor = 'email_headers' AND a.selector_type = 'EMAIL'
JOIN entity_relationship r ON r.dst_entity_id = a.entity_id AND r.relationship_type = 'HAS_SELECTOR'
JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
LEFT JOIN entity e ON e.id = n.entity_id
WHERE n.dataset_ids @> ARRAY[CAST(:ds AS text)] AND n.extractor = 'email_headers' AND n.entity_attribute = 'name'
  AND position(' ' IN n.normalized_value) = 0 AND n.normalized_value = split_part(a.normalized_value, '@', 1)
  AND (n.entity_id IS NULL OR (e.entity_type = 'PERSON' AND e.is_provisional
       AND position(' ' IN e.display_name_normalized) = 0))
GROUP BY n.id
HAVING count(DISTINCT r.src_entity_id) = 1 AND min(r.src_entity_id) IS DISTINCT FROM min(n.entity_id)
"""


async def _resolve_short_names(session: AsyncSession, dataset_id: str) -> Counter:
    """Within-document coreference: `Greg` in an email that also names `Greg Wexley` is that Greg Wexley.

    A one-word person mention (or `Mr. Wexley`) -- unresolved, or sitting on a one-word
    auto-created person -- takes the entity of the one fuller, resolved person name in the
    same file it can stand for. Two candidates (`Greg Wexley`, `Greg Jones`) decide nothing.
    A header name that is just its own address's local part (`wexley213 <wexley213@…>`) takes
    the entity of whoever owns that address. Auto-created entities emptied this way are dropped.
    """
    out: Counter = Counter()
    handles = (await session.execute(text(_HANDLE_OWNER_SQL), {"ds": dataset_id})).all()
    for row in handles:
        await session.execute(update(MentionTable).where(MentionTable.id == row.id).values(entity_id=row.owner_id))
    out["mentions_attached"] += len(handles)
    rows = (await session.execute(text(_SHORT_NAME_SQL), {"ds": dataset_id})).all()
    fuller: dict[str, list[tuple[str, str]]] = {}
    for row in rows:
        if row.kind == "fuller":
            fuller.setdefault(row.doc_id, []).append((row.surface_text, row.entity_id))
    moves: dict[str, list[str]] = {}
    for row in rows:
        if row.kind != "short" or row.doc_id not in fuller:
            continue
        targets = {eid for surface, eid in fuller[row.doc_id] if short_name_refers_to(row.surface_text, surface)}
        if len(targets) == 1 and (target := targets.pop()) != row.entity_id:
            moves.setdefault(target, []).append(row.id)
    for target, mention_ids in moves.items():
        for start in range(0, len(mention_ids), 5000):
            await session.execute(
                update(MentionTable)
                .where(MentionTable.id.in_(mention_ids[start : start + 5000]))
                .values(entity_id=target)
            )
        out["mentions_attached"] += len(mention_ids)
    out["entities_emptied"] = await PostgresEntityRepository(session=session).delete_empty_provisional(dataset_id)
    await session.commit()
    return out


async def _entity_weights(session: AsyncSession, entity_ids: list[str]) -> dict[str, tuple[bool, int]]:
    """`entity_id -> (verified, mention count)`: which side of a merge survives."""
    mentions = select(func.count()).select_from(MentionTable).where(MentionTable.entity_id == EntityTable.id)
    rows = await session.execute(
        select(EntityTable.id, is_canonical_entity(), mentions.scalar_subquery()).where(
            any_of(EntityTable.id, entity_ids)
        )
    )
    return {eid: (bool(canonical), n) for eid, canonical, n in rows}


class _SureMerge(NamedTuple):
    survivor_id: str
    absorbed_id: str
    score: float
    method: EntityMatchMethod
    explanation: ResolutionExplanation


async def _apply_sure_merges(session: AsyncSession, dataset_id: str, merges: list[_SureMerge]) -> int:
    """Merge every group of entities the merge rules link into one survivor. Returns entities merged.

    Rule matches link entities into groups (`Greg CF Wexley` ~ `Greg C Wexley` ~ `Greg C. Wexley`), so a
    runner-up that is just another spelling of the same person holds nothing up. A group folds into its
    verified entity, else the member with the most mentions. A group linking two verified entities is
    left to an analyst, and a person who joined only through other members joins only when the name
    agrees with the survivor's; those links are filed as merge suggestions instead.

    Each merged entity's names get a confirmed, system-made resolution to the survivor carrying the
    rule: the record of what happened and the handle for undoing it -- unmerging that name group
    rejects it, so the pair is never merged or suggested again.
    """
    ematch_repo = PostgresEntityMatchRepository(session=session)
    parent: dict[str, str] = {}

    def root(entity_id: str) -> str:
        while parent.setdefault(entity_id, entity_id) != entity_id:
            parent[entity_id] = parent[parent[entity_id]]
            entity_id = parent[entity_id]
        return entity_id

    for m in merges:
        parent[root(m.absorbed_id)] = root(m.survivor_id)
    groups: dict[str, list[_SureMerge]] = defaultdict(list)
    for m in merges:
        groups[root(m.survivor_id)].append(m)

    merged = 0
    for links in groups.values():
        members = {e for m in links for e in (m.survivor_id, m.absorbed_id)}
        rows = {
            r.id: r
            for r in (await session.execute(select(EntityTable).where(any_of(EntityTable.id, members)))).scalars()
        }
        if len(rows) < len(members) or len({r.entity_type for r in rows.values()}) > 1:
            continue
        weights = await _entity_weights(session, list(members))
        canonical = [e for e in members if weights[e][0]]
        if len(canonical) > 1:
            await _suggest_merges(ematch_repo, dataset_id, links)
            await session.commit()
            continue
        survivor = canonical[0] if canonical else max(members, key=lambda e: (weights[e][1], e))
        touches = {
            e for m in links if survivor in (m.survivor_id, m.absorbed_id) for e in (m.survivor_id, m.absorbed_id)
        }
        joined = {
            e
            for e in members - {survivor}
            if e in touches
            or rows[e].entity_type != EntityType.PERSON
            or same_person(rows[e].display_name or "", rows[survivor].display_name or "")
        }
        # the rule recorded for a member: its own link to the survivor when it has one
        why = {
            e: m
            for m in sorted(links, key=lambda m: survivor in (m.survivor_id, m.absorbed_id))
            for e in (m.survivor_id, m.absorbed_id)
        }
        await _suggest_merges(
            ematch_repo, dataset_id, [m for m in links if not {m.survivor_id, m.absorbed_id} - {survivor} <= joined]
        )
        for absorbed in sorted(joined):
            keys = list(
                (
                    await session.execute(
                        select(MentionTable.normalized_value)
                        .where(
                            MentionTable.entity_id == absorbed,
                            MentionTable.entity_attribute == "name",
                            MentionTable.normalized_value.is_not(None),
                        )
                        .distinct()
                    )
                ).scalars()
            )
            matched_name, matched_key = rows[absorbed].display_name, rows[absorbed].display_name_normalized
            await fold_entity(session, source_id=absorbed, target_id=survivor, keep_target_on_conflict=True)
            link = why[absorbed]
            for key in [
                k for k in keys if k and " " in k
            ]:  # a one-word short name (`Daniel`) is never settled name-wide
                await ematch_repo.create_name_group_match(
                    EntityMatchCreate(
                        dataset_id=dataset_id,
                        entity_id=survivor,
                        normalized_value=key,
                        similarity_score=link.score,
                        match_method=link.method,
                        explanation=link.explanation.model_copy(
                            update={"merged_with": matched_name if key != matched_key else None}
                        ),
                    ),
                    confirmed=True,
                )
            merged += 1
        await session.commit()
    return merged


async def _suggest_merges(ematch_repo: PostgresEntityMatchRepository, dataset_id: str, links: list[_SureMerge]) -> None:
    """File rule links that weren't merged (their group needs an analyst) as ordinary merge suggestions; caller commits."""
    for m in links:
        await ematch_repo.create_merge_match(
            EntityMatchCreate(
                dataset_id=dataset_id,
                entity_id=m.survivor_id,
                provisional_entity_id=m.absorbed_id,
                similarity_score=m.score,
                match_method=m.method,
                explanation=m.explanation.model_copy(update={"band": ResolutionBand.REVIEW, "auto_rule": None}),
            )
        )


class _EntityRun(NamedTuple):
    """What every entity unit of one run shares."""

    config: EntityResolutionConfig
    dataset_id: str
    name_df: dict[str, int]
    surname_words: frozenset[str]
    sure_merges: list["_SureMerge"] | None


async def _score_entities(session: AsyncSession, rows: list[_EntityRow], *, run: _EntityRun) -> Counter:
    """Score a chunk of auto-created entities against other entities; file merge suggestions for the review band.

    The smaller, auto-created side is the one proposed to merge into the other. A candidate a
    `merge_rule` covers goes to `sure_merges` instead, to be merged by group once every unit has been
    scored (`_apply_sure_merges`). Pairs an analyst rejected (a merge, or this name group unmerged from
    the other entity) are neither merged nor suggested. One query per kind for the chunk, one commit.
    """
    config, dataset_id = run.config, run.dataset_id
    found = await PostgresEntityRepository(session=session).get_resolution_candidates_many(
        {row.id: CandidateRequest(name=row.display_name, entity_type=row.entity_type) for row in rows},
        dataset_id=dataset_id,
        cross_dataset=config.cross_dataset,
        limit=config.candidate_limit,
    )
    candidates = {
        row.id: kept
        for row in rows
        if (
            kept := [
                c
                for c in found.get(row.id, [])
                if c.entity.id != row.id and normalize_name(c.entity.display_name or "") != row.key
            ]
        )
    }
    ematch_repo = PostgresEntityMatchRepository(session=session)
    rejected = await ematch_repo.rejected_merge_targets_for_entities(
        dataset_id=dataset_id, names={row.id: row.key for row in rows if row.id in candidates}
    )
    candidates = {
        row_id: kept
        for row_id, found_here in candidates.items()
        if (kept := [c for c in found_here if c.entity.id not in rejected.get(row_id, set())])
    }
    scoring = [row for row in rows if row.id in candidates]
    own = await _candidate_details(session, [row.id for row in scoring])
    sampled = await _entity_mention_sample(session, [row.id for row in scoring])
    neighbours = await _groups_neighbours(session, sampled)
    detail = await _candidate_details(session, sorted({c.entity.id for row in scoring for c in candidates[row.id]}))
    with_faces = await _people_with_faces(session, [row.id for row in scoring if row.entity_type == EntityType.PERSON])

    live_by_row: dict[str, list[ScoredCandidate]] = {}
    for row in scoring:
        mine = own.get(row.id)
        mi = MentionScoringInput(
            name=row.display_name,
            normalized_name=row.key,
            entity_type=row.entity_type,
            provenance="text",
            selector_values=mine.selector_values if mine else frozenset(),
            neighbor_entity_ids=neighbours.get(row.id, frozenset()) | (mine.neighbour_ids if mine else frozenset()),
            attributes=mine.attributes if mine else {},
            addresses=mine.addresses if mine else {},
            name_df=max(1, run.name_df.get(row.key, 0)),
            surname_words=run.surname_words,
        )
        faces = (
            await _face_similarity(session, row.id, [c.entity.id for c in candidates[row.id]])
            if row.id in with_faces
            else {}
        )
        scored = [
            _score_entity_candidate(mi, c, detail.get(c.entity.id), faces.get(c.entity.id), config)
            for c in candidates[row.id]
        ]
        decide(scored, config)
        live_by_row[row.id] = sorted(
            (s for s in scored if not s.vetoed and s.score >= config.review_low), key=lambda s: s.score, reverse=True
        )[:_REVIEW_ROWS_PER_GROUP]
    weights = await _entity_weights(session, sorted({s.entity_id for live in live_by_row.values() for s in live}))

    out: Counter = Counter()
    keep: dict[str, set[str]] = {row.id: set() for row in rows}
    for row in scoring:
        live = live_by_row[row.id]
        runner_up = live[1].score if len(live) > 1 else None
        names = {c.entity.id: c.entity.display_name or "" for c in candidates[row.id]}
        for sc in live:
            canonical, mentions = weights.get(sc.entity_id, (False, 0))
            row_survives = not canonical and mentions < row.mentions
            explanation = build_explanation(
                sc, candidates_considered=len(live), runner_up_score=runner_up, config=config
            )
            rule = (
                merge_rule(row.display_name, names[sc.entity_id], entity_type=row.entity_type, sc=sc)
                if run.sure_merges is not None
                else None
            )
            if rule is not None and run.sure_merges is not None:
                survivor, absorbed = (row.id, sc.entity_id) if row_survives else (sc.entity_id, row.id)
                run.sure_merges.append(
                    _SureMerge(
                        survivor_id=survivor,
                        absorbed_id=absorbed,
                        score=sc.score,
                        method=dominant_method(sc),
                        explanation=explanation.model_copy(update={"band": ResolutionBand.AUTO, "auto_rule": rule}),
                    )
                )
                out["sure_merges"] += 1
                continue
            await ematch_repo.create_merge_match(
                EntityMatchCreate(
                    dataset_id=dataset_id,
                    entity_id=row.id if row_survives else sc.entity_id,
                    provisional_entity_id=sc.entity_id if row_survives else row.id,
                    similarity_score=sc.score,
                    match_method=dominant_method(sc),
                    explanation=explanation,
                ),
            )
            if not row_survives:
                keep[row.id].add(sc.entity_id)
            out["merges_proposed"] += 1
    await ematch_repo.prune_merges_pending(dataset_id=dataset_id, keep=keep)
    await session.commit()
    return out


async def suggest_merges_for_entity(session: AsyncSession, entity_id: str) -> int:
    """Score one auto-created person / organization now, as a run would, and file its merge suggestions.

    For an entity an analyst just changed (its type), so its duplicates show without waiting for the next
    run. Nothing is merged. Returns the suggestions filed.
    """
    entity = await session.get(EntityTable, entity_id)
    if entity is None or not entity.is_provisional or not entity.display_name or entity.entity_type not in _NAME_TYPES:
        return 0
    key = entity.display_name_normalized
    scope = current_scope()
    dataset_ids = [d for d in entity.dataset_ids if scope is None or d in scope.writable]
    _, mentions = (await _entity_weights(session, [entity_id])).get(entity_id, (False, 0))
    row = _EntityRow(entity_id, entity.entity_type, entity.display_name, key, False, mentions, entity.date_created)
    proposed = 0
    for dataset_id in dataset_ids:
        same_name = await session.scalar(
            select(func.count()).where(
                EntityTable.display_name_normalized == key,
                EntityTable.dataset_ids.contains([dataset_id]),
                EntityTable.entity_type.in_(_NAME_TYPES),
            )
        )
        run = _EntityRun(
            config=DEFAULT_RESOLUTION_CONFIG,
            dataset_id=dataset_id,
            name_df={key: same_name or 0},
            surname_words=_name_words(await _person_names(session, dataset_id)).surnames,
            sure_merges=None,
        )
        proposed += (await _score_entities(session, [row], run=run))["merges_proposed"]
    return proposed


async def _score_entity_chunk(session: AsyncSession, rows: list[_EntityRow], *, run: _EntityRun) -> Counter:
    """`_score_entities`, redone entity by entity (each on its own session) when the chunk fails as a whole."""
    try:
        return await _score_entities(session, rows, run=run)
    except Exception as exc:  # noqa: BLE001 -- isolate the bad entity instead of losing the chunk
        await session.rollback()
        if len(rows) == 1:
            raise
        logger.warning(f"score chunk from {rows[0].display_name!r} failed ({exc}); retrying entity by entity")
        totals: Counter = Counter()
        for row in rows:
            totals += await _isolated(engine_of(session), row.display_name, _score_entities, [row], run=run)
        return totals


def _score_entity_candidate(
    mi: MentionScoringInput,
    c: ResolutionCandidate,
    d: "_CandDetail | None",
    face_similarity: float | None,
    config: EntityResolutionConfig,
) -> ScoredCandidate:
    """Score one blocked entity against an auto-created entity (pure)."""
    return score_candidate(
        mi,
        CandidateScoringInput(
            entity_id=c.entity.id,
            entity_type=c.entity.entity_type,
            display_name=c.entity.display_name or "",
            aliases=d.aliases if d else (),
            selector_values=d.selector_values if d else frozenset(),
            neighbor_entity_ids=d.neighbour_ids if d else frozenset(),
            attributes=d.attributes if d else {},
            trigram_score=c.trigram_score,
            blocked_by=tuple(c.blocked_by),
            face_similarity=face_similarity,
            addresses=d.addresses if d else {},
        ),
        config,
    )


async def _entity_mention_sample(session: AsyncSession, entity_ids: list[str]) -> dict[str, list[str]]:
    """Each entity's first `_NEIGHBOUR_SAMPLE` mention ids (by id), for `_groups_neighbours`."""
    if not entity_ids:
        return {}
    ranked = (
        select(
            MentionTable.entity_id,
            MentionTable.id,
            func.row_number().over(partition_by=MentionTable.entity_id, order_by=MentionTable.id).label("n"),
        )
        .where(MentionTable.entity_id == any_(cast(entity_ids, ARRAY(String))))
        .subquery()
    )
    sample: dict[str, list[str]] = defaultdict(list)
    for entity_id, mention_id in await session.execute(
        select(ranked.c.entity_id, ranked.c.id).where(ranked.c.n <= _NEIGHBOUR_SAMPLE)
    ):
        sample[entity_id].append(mention_id)
    return sample


async def _people_with_faces(session: AsyncSession, person_ids: list[str]) -> set[str]:
    """The people among these with a usable face (most auto-created people have none, so skip their face query)."""
    if not person_ids:
        return set()
    rows = await session.execute(
        text(
            "SELECT DISTINCT person_id FROM face WHERE person_id = ANY(CAST(:ids AS varchar[])) "
            "AND date_rejected IS NULL AND embedding IS NOT NULL"
        ),
        {"ids": person_ids},
    )
    return set(rows.scalars())


async def _isolated(engine, label: str, fn, *args, **kw) -> Counter:  # noqa: ANN001
    """Run one unit's work on its own session; a failure is logged and skipped (a re-run retries it)."""
    try:
        async with AsyncSession(engine, expire_on_commit=False) as s:
            return await fn(s, *args, **kw)
    except Exception as exc:  # noqa: BLE001 -- one bad unit shouldn't fail the sweep
        logger.warning(f"resolve {label!r} failed: {exc}")
        return Counter()


async def _run_units(
    session: AsyncSession,
    items: list,
    work,  # noqa: ANN001
    *,
    concurrency: int,
    step: str,
    report: StepReporter,
    label,  # noqa: ANN001
    size: Callable[[Any], int] = lambda _: 1,
    progress: tuple[int, int] | None = None,
) -> Counter:
    """`work(session, item)` for every item, `concurrency` at a time, reporting `step` progress in units (`size`).

    `progress` = (units already done, units in the whole step) when one step spans several calls.
    """
    totals: Counter = Counter()
    done, total = progress or (0, sum(size(item) for item in items))
    reported = done
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(item) -> Counter:  # noqa: ANN001
        nonlocal done, reported
        async with sem:
            result = await _isolated(engine_of(session), label(item), work, item)
        done += size(item)
        if done - reported >= 50 or done == total:
            reported = done
            await report(step, done, total)
        return result

    for result in await asyncio.gather(*(_one(item) for item in items)):
        totals += result
    if not items:
        await report(step, done, total)
    return totals


async def _resolve_named_things(session: AsyncSession, dataset_id: str) -> Counter:
    """Products and named groups (a team, club or committee): one entity per type and name key.

    Each unresolved name mention of these types links to the entity of its type whose name key it shares,
    created (from its most common spelling) when none exists. Their names are distinctive enough that
    the person / organization scoring isn't needed.
    """
    out: Counter = Counter()
    rows = (
        await session.execute(
            select(
                MentionTable.entity_type,
                MentionTable.normalized_value,
                func.array_agg(MentionTable.id),
                func.mode().within_group(MentionTable.surface_text),
            )
            .where(
                in_dataset(dataset_id),
                MentionTable.entity_id.is_(None),
                MentionTable.entity_type.in_(_NAMED_THING_TYPES),
                MentionTable.entity_attribute == "name",
                MentionTable.normalized_value.is_not(None),
            )
            .group_by(MentionTable.entity_type, MentionTable.normalized_value)
        )
    ).all()
    mention_repo = PostgresMentionRepository(session=session)
    entity_repo = PostgresEntityRepository(session=session)
    for entity_type, key, mention_ids, spelling in rows:
        entity_id = (
            await session.execute(
                select(EntityTable.id)
                .where(
                    EntityTable.entity_type == entity_type,
                    EntityTable.display_name_normalized == key,
                    resolvable_in(dataset_id),
                )
                .order_by(EntityTable.date_created)
                .limit(1)
            )
        ).scalar()
        if entity_id is None:
            entity = await entity_repo.create_entity(
                EntityCreate(
                    dataset_ids=[dataset_id],
                    entity_type=entity_type,
                    display_name=spelling.strip()[:200],
                    source=EntitySource.EXTRACTION,
                ),
            )
            entity_id = entity.id
            out[f"{entity_type.value}_entities_created"] += 1
        out[f"{entity_type.value}_mentions_attached"] += await mention_repo.attach_many(mention_ids, entity_id)
    await session.commit()
    return out


async def resolve_entities_workflow(
    session: AsyncSession,
    dataset_id: str,
    *,
    config: EntityResolutionConfig | None = None,
    min_mentions: int | None = None,
    create: bool | None = None,
    concurrency: int = 8,
    entities_since: datetime | None = None,
    last_run: tuple[datetime, datetime] | None = None,
    report: StepReporter = _no_report,
) -> dict[str, int]:
    """Match and decide every resolution unit -- one name key -- of a dataset. Returns per-outcome counts.

    1. **Same names** (`_settle_same_names`): fold same-type auto-created duplicates, attach a
       unit's names to its auto-created entity, ask about same name / other type.
    2. **Names**: score each remaining unit's unresolved names against entities -- attach on the
       safe rule, suggest the review band, create one auto-created entity when nothing matched.
    3. **Entities**: score auto-created entities created after `entities_since` (all when None)
       against other entities -- merge suggestions for the review band.

    With `last_run` (when the last run with the same settings started and finished), step 2 rescores only the
    names something changed for since then (`_names_to_rescore`); the rest keep their decisions.

    Units run `concurrency` at a time, each on its own session. Linking and the other derived
    steps are the caller's (`resolution.resolution_workflow`).
    """
    config = config or DEFAULT_RESOLUTION_CONFIG
    if min_mentions is not None or create is not None:
        config = config.model_copy(
            update={
                "min_mentions": min_mentions if min_mentions is not None else config.min_mentions,
                "create_provisional": create if create is not None else config.create_provisional,
            }
        )
    mention_repo = PostgresMentionRepository(session=session)

    # proposals from the retired `group-duplicates` pass; units now cover them
    await session.execute(
        delete(EntityMatchTable).where(
            EntityMatchTable.dataset_id == dataset_id,
            EntityMatchTable.status == EntityMatchStatus.PENDING,
            EntityMatchTable.explanation.has_key("group"),
        )
    )
    tags = await _name_tags(session, dataset_id)
    words = _name_words([*_person_spellings(tags), *await _person_names(session, dataset_id)])
    dissolved = await _dissolve_given_name_entities(session, dataset_id, words.given)
    name_types, split_types = await _name_types(session, dataset_id, tags, words.given | known_given_names())
    wrong_type_dissolved = await _dissolve_wrong_type_entities(session, dataset_id, name_types)
    person_groups = await mention_repo.unresolved_name_groups(dataset_id=dataset_id, entity_types=_NAME_TYPES)
    shared_keys = {g["normalized_value"] for g in person_groups if _word(g["normalized_value"]) in words.shared_given}
    decisions_applied = await _apply_confirmed_name_groups(session, dataset_id, shared_given=frozenset(shared_keys))
    taken_apart = await take_apart_shared_words(session, dataset_id)
    ambiguous = set(
        (
            await session.execute(
                text("SELECT normalized_value FROM name_group WHERE dataset_id = :ds AND is_ambiguous"),
                {"ds": dataset_id},
            )
        ).scalars()
    )
    groups_by_key = {
        g["normalized_value"]: g
        for g in await mention_repo.unresolved_name_groups(dataset_id=dataset_id, entity_types=_NAME_TYPES)
        if _is_meaningful_name(g["normalized_value"]) and g["normalized_value"] not in ambiguous
    }
    for key, group in groups_by_key.items():
        if key in name_types:
            group["entity_type"] = name_types[key]
        group["type_undecided"] = key in split_types
    entity_units = await _entity_units(session, dataset_id)
    settled = await _settle_same_names(
        session, dataset_id=dataset_id, entity_units=entity_units, groups_by_key=groups_by_key, report=report
    )

    groups = list(groups_by_key.values())
    surname_words = words.surnames
    name_df = await _entity_name_frequency(session, dataset_id, cross_dataset=config.cross_dataset)
    colocated = await _colocated_selector_values(session, dataset_id)
    name_keys = _group_name_keys(groups)
    key_signal = await _groups_with_key_signal(session, name_keys)
    names_unchanged = 0
    if last_run is not None:
        rescore = await _names_to_rescore(
            session, dataset_id=dataset_id, last_run=last_run, name_keys=name_keys, colocated=colocated
        )
        if rescore is not None:
            kept = [g for g in groups if g["normalized_value"] in rescore]
            names_unchanged = len(groups) - len(kept)
            logger.info(
                f"Rescoring {len(kept):,} of {len(groups):,} names "
                f"({names_unchanged:,} unchanged since the last run finished, {last_run[1]:%Y-%m-%d %H:%M})"
            )
            groups = kept

    name_run = _NameRun(
        config=config,
        dataset_id=dataset_id,
        name_df=name_df,
        colocated=colocated,
        key_signal=key_signal,
        surname_words=surname_words,
        given_words=words.given,
    )

    async def _score_names(s: AsyncSession, chunk: list[dict]) -> Counter:
        return await _resolve_chunk(s, chunk, run=name_run)

    # Groups that can become entities first (scored against verified entities only, so their order
    # doesn't matter); then the rest, which only attach or ask, against everything that now exists.
    groups.sort(key=_unit_order)
    creators = [g for g in groups if _can_create(g, config, words.given)]
    others = [g for g in groups if not _can_create(g, config, words.given)]
    names = Counter()
    for batch, before in ((creators, 0), (others, len(creators))):
        names += await _run_units(
            session,
            [batch[start : start + _NAME_CHUNK] for start in range(0, len(batch), _NAME_CHUNK)],
            _score_names,
            concurrency=concurrency,
            step="names",
            report=report,
            label=lambda chunk: chunk[0]["normalized_value"],
            size=len,
            progress=(before, len(groups)),
        )

    short = await _resolve_short_names(session, dataset_id)
    await report("short_names", 1, 1)
    entity_units = await _entity_units(session, dataset_id)  # short names may have emptied some

    keepers = {key: _keeper(rows) for key, rows in entity_units.items()}
    new_entities = [
        keeper
        for key, keeper in keepers.items()
        if not keeper.is_canonical and (entities_since is None or keeper.date_created > entities_since)
    ]

    sure_merges: list[_SureMerge] = []
    entity_run = _EntityRun(
        config=config, dataset_id=dataset_id, name_df=name_df, surname_words=surname_words, sure_merges=sure_merges
    )

    async def _score_entity(s: AsyncSession, chunk: list[_EntityRow]) -> Counter:
        return await _score_entity_chunk(s, chunk, run=entity_run)

    entities = await _run_units(
        session,
        [new_entities[start : start + _NAME_CHUNK] for start in range(0, len(new_entities), _NAME_CHUNK)],
        _score_entity,
        concurrency=concurrency,
        step="entities",
        report=report,
        label=lambda chunk: chunk[0].display_name,
        size=len,
    )

    named_things = await _resolve_named_things(session, dataset_id)
    await report("counts", 0, 5, detail="sure merges")
    entities_merged = await _apply_sure_merges(session, dataset_id, sure_merges)
    await report("counts", 1, 5, detail="display names")
    names_repicked = await refresh_display_names(session, dataset_id=dataset_id)
    await session.commit()
    await report("counts", 2, 5, detail="name counts")
    name_groups_recounted = await refresh_name_groups(session, dataset_ids=[dataset_id], checkpoint=session.commit)
    await session.commit()
    await report("counts", 3, 5, detail="entity evidence counts")
    entity_counts_recounted = await refresh_entity_evidence(
        session, dataset_ids=[dataset_id], checkpoint=session.commit
    )
    await session.commit()
    await report("counts", 4, 5, detail="ambiguous names")
    names_ambiguous = await mark_ambiguous_names(session, dataset_id)
    await report("counts", 5, 5)

    counts = {
        "decisions_applied": decisions_applied,
        "units": len(set(groups_by_key) | set(entity_units)),
        "names_unchanged": names_unchanged,
        "name_groups_recounted": name_groups_recounted,
        "entity_counts_recounted": entity_counts_recounted,
        "names_marked_ambiguous": names_ambiguous,
        "ambiguous_entities_taken_apart": taken_apart,
        "entities_folded": settled["entities_folded"],
        "names_attached_by_name": settled["names_attached"],
        "same_name_suggestions": settled["same_name_proposed"],
        "names_auto_resolved": names["names_auto_resolved"],
        "names_attached_by_rule": names["names_attached_by_rule"],
        "names_in_review": names["names_in_review"],
        "entities_created": names["entities_created"],
        "mentions_attached": settled["mentions_attached"] + names["mentions_attached"],
        "names_left_for_review": names["names_left_for_review"],
        "entities_scored": len(new_entities),
        "merge_suggestions": entities["merges_proposed"],
        "entities_merged": entities_merged,
        "short_names_attached": short["mentions_attached"],
        "entities_emptied": short["entities_emptied"],
        "display_names_repicked": names_repicked,
        "wrong_type_entities_dissolved": wrong_type_dissolved,
        "given_name_entities_dissolved": dissolved,
        **named_things,
    }
    logger.success(f"Resolved entities for dataset {dataset_id}: {counts}")
    return counts
