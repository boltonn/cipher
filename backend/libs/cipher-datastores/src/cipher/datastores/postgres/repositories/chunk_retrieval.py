"""Postgres implementation of `ChunkRetrievalRepository`.

One `chunk` table (text + embedding + optional `text_tsv`) joined to `mention`
for entity/graph filtering, so keyword + semantic + entity + multi-hop graph is a
single SQL query. A chunk is a slice of a **text**, shared by every file (copy) and
dataset holding it (`text_id`, `dataset_ids`), so results are one per text; each shows
the earliest copy the reader can see that passes the copy-level filters. A summary of a file
without text hangs on its bytes (`sha256`) instead: results are one per **content key**,
`coalesce(text_id, sha256)`, and a file's key is its text, else its bytes. Copy-level
filters (senders and recipients, source tags, message states, file type, content tags)
must all hold on that same copy. See docs/search.md and docs/proposals/shared-content.md.

Keyword ranking is `RETRIEVAL__TEXT_RANKER`:
  - `pg_search`  -> ParadeDB BM25 (`|||`) with an ICU tokenizer  [default]
  - `core`       -> `text_tsv @@ to_tsquery(...)`, `ts_rank_cd`, accent-insensitive (`unaccent`)
`pgroonga` / `pg_bigm` are recognised but fall through to `core` here until their
index paths are added. A ranker whose extension isn't installed downgrades a rung
(`effective_text_ranker`), so search works on plain Postgres.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any

from loguru import logger
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.retrieval import ChunkRetrievalRepository, ChunkSpan
from cipher.datastores.postgres.index_progress import execute_with_index_progress
from cipher.datastores.postgres.repositories.correspondence import ROLE_PATHS, copy_conditions, identity_sql
from cipher.datastores.postgres.repositories.extracted_text import content_datasets
from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.search_facets import FacetKind, precounted_search_facets
from cipher.datastores.postgres.tables.chunk import CHUNK_EMBEDDING_DIMENSION
from cipher.datastores.postgres.utils import affected_rows, normalize_name
from cipher.datastores.postgres.vector_indexes import VectorPath, text_array_literal, vector_path
from cipher.datastores.postgres.vectors import candidates_sql, quantized_index_sql
from cipher.datastores.vector_search import CHUNK_OVERSAMPLE, MAX_SCAN_TUPLES
from cipher.schemas.content.document import ScoredDocumentTextChunk
from cipher.schemas.content.email import ScoredEmailTextChunk
from cipher.schemas.content.results import FileSearchResult, MonthCount, PaginatedFileSearchResponse, ResultShape
from cipher.schemas.content.search import (
    SUMMARY_CHUNK_INDEX,
    ChunkFilters,
    ChunkSortField,
    FoundIn,
    MentionMatch,
    MentionSpan,
    RetrievalMode,
    RetrievalQuery,
    SourceValueCount,
    TextChunk,
    chunk_id_for,
    content_key,
)

_BM25_INDEX = "ix_chunk_text_bm25"
# Content dates are in the index so a date range is a range query inside it: outside it, pg_search checks
# each keyword match's table row per bound, which ran "gas" in six months of Enron for over ten minutes.
BM25_INDEX_SQL = (
    f"CREATE INDEX {_BM25_INDEX} ON chunk USING bm25 "
    "(id, text, text_translated, text_id, dataset_ids, filetype_groups, language, date_content_min, date_content_max) "
    "WITH (key_field='id', text_fields='"
    '{"text": {"tokenizer": {"type": "icu"}}, "text_translated": {"tokenizer": {"type": "icu"}}, '
    '"dataset_ids": {"tokenizer": {"type": "keyword"}, "fast": true}}\')'
)
_HNSW_INDEX = "ix_chunk_embedding_bq"
_TSV_INDEX = "ix_chunk_text_tsv"
# Search indexes are dropped before a bulk embed and rebuilt after -- HNSW and
# pg_search both maintain internal structures that don't survive a killed write
# mid-load, and per-batch maintenance is slow. The plain btree/PK indexes stay.
_SEARCH_INDEXES = (_BM25_INDEX, _HNSW_INDEX, _TSV_INDEX)
_RRF_K = 60
_MAX_CHUNKS_PER_TEXT = 50
# Candidate pool for semantic / hybrid ranking before grouping by text -- mirrors
# ES kNN `num_candidates`. `total` for those modes is a floor over this pool.
_MIN_POOL = 500
# Keyword `total` counts texts over at most this many matching chunks: exact below it, a floor
# above it. An uncapped count grows with how common the term is (813 ms p50 at 875k chunks).
_KEYWORD_COUNT_CAP = 5_000
# Keyword ranker -> (Postgres extension it needs, ranker it downgrades to without it).
_RANKER_LADDER: dict[str, tuple[str, str]] = {
    "pg_search": ("pg_search", "pgroonga"),
    "pgroonga": ("pgroonga", "bigm"),
    "bigm": ("pg_bigm", "core"),
}
# Configured ranker -> the one this database supports; resolved once per process.
_effective_rankers: dict[str, str] = {}
# A mention filter resolved to at most this many texts goes into the candidate stage as a list;
# a longer one is checked per candidate after it, over a wider pool.
STAGE_A_TEXT_LIMIT = 5_000
_WIDE_POOL_FACTOR = 4
# The same-copy check dropping more than this share of a full pool widens the pool once.
_EXACT_DROP_SHARE = 0.5
_CHUNK_COLUMNS = (
    "c.id, c.text_id, c.sha256, coalesce(c.text_id, c.sha256) AS content_key, c.dataset_ids, c.filetype_groups, c.chunk_index, c.start_offset, c.end_offset, c.text, "
    "c.text_translated, c.is_summary, c.generated_by, c.language, c.date_created, c.date_content"
)


def effective_text_ranker(configured: str, *, installed: set[str]) -> str:
    """The keyword ranker that actually runs: each rung missing its extension downgrades one rung."""
    ranker = configured
    while ranker in _RANKER_LADDER and _RANKER_LADDER[ranker][0] not in installed:
        ranker = _RANKER_LADDER[ranker][1]
    return ranker


def _as_utc(value: datetime | None) -> datetime | None:
    """Content dates are parsed naive from metadata; store them as UTC."""
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


# ---- copies: the files holding a text, and the filters that apply to one copy ----


def chunk_key_in(param: str) -> str:
    """The chunk's content key (its text, else its bytes) is in the text[] `param`; either index answers it."""
    return f"(c.text_id = ANY(cast(:{param} AS text[])) OR c.sha256 = ANY(cast(:{param} AS text[])))"


def copies_of(param: str, *, alias: str = "f") -> str:
    """The file is a copy of one of the content keys in `param`: it holds that text, or (no text) those bytes."""
    keys = f"cast(:{param} AS text[])"
    return f"({alias}.text_id = ANY({keys}) OR ({alias}.text_id IS NULL AND {alias}.sha256 = ANY({keys})))"


def file_key(alias: str = "f") -> str:
    """A file's content key: its text, else its bytes."""
    return f"coalesce({alias}.text_id, {alias}.sha256)"


def has_chunks(alias: str = "f") -> str:
    """The file has something searchable: a text, or a summary of its bytes."""
    return f"({alias}.text_id IS NOT NULL OR EXISTS (SELECT 1 FROM chunk s WHERE s.sha256 = {alias}.sha256))"


def has_party_filter(filters: ChunkFilters) -> bool:
    """Whether a sender / recipient / participant filter is set (dates then apply per copy too)."""
    return bool(filters.sent_from or filters.sent_to or filters.participants)


def copy_scope(filters: ChunkFilters, params: dict, *, alias: str = "f") -> list[str]:
    """The request's dataset scope on a copy (row-level security limits it further under a scoped session)."""
    conditions = []
    if filters.dataset_ids is not None:
        params["copy_dataset_ids"] = list(filters.dataset_ids)
        conditions.append(f"{alias}.dataset_id = ANY(cast(:copy_dataset_ids AS text[]))")
    return conditions


def filetype_condition(
    groups: list[str] | None, filetypes: list[str] | None, params: dict, *, alias: str, key: str
) -> str | None:
    """The file is of any of these filetype groups or filetypes (a group ticked whole, or single filetypes)."""
    either = []
    if groups:
        params[f"{key}_groups"] = list(groups)
        either.append(f"{alias}.filetype_group = ANY(cast(:{key}_groups AS text[]))")
    if filetypes:
        params[f"{key}_types"] = list(filetypes)
        either.append(f"{alias}.filetype = ANY(cast(:{key}_types AS text[]))")
    return "(" + " OR ".join(either) + ")" if either else None


def structure_conditions(filters: ChunkFilters, params: dict, *, alias: str = "f") -> list[str]:
    """Attachments (with / without, of which types) and where the copy was found (any of)."""
    conditions = []
    if filters.has_attachments is not None:
        attachment = f"a.parent_id = {alias}.id AND a.is_attachment"
        of_type = filetype_condition(
            filters.attachment_filetype_groups, filters.attachment_filetypes, params, alias="a", key="attachment"
        )
        if filters.has_attachments and of_type:
            attachment += f" AND {of_type}"
        exists = f"EXISTS (SELECT 1 FROM file a WHERE {attachment})"
        conditions.append(exists if filters.has_attachments else f"NOT {exists}")
    found = {
        FoundIn.TOP_LEVEL: f"{alias}.parent_id IS NULL",
        FoundIn.EMAIL_ATTACHMENT: f"{alias}.is_attachment",
        FoundIn.EMAIL_INLINE: (
            f"NOT {alias}.is_attachment AND EXISTS (SELECT 1 FROM file pe WHERE pe.id = {alias}.parent_id "
            "AND pe.filetype_group = 'email')"
        ),
        FoundIn.ARCHIVE_MEMBER: (
            f"EXISTS (SELECT 1 FROM file pa WHERE pa.id = {alias}.parent_id AND pa.filetype_group = 'archive')"
        ),
        FoundIn.IN_DOCUMENT: (
            f"NOT {alias}.is_attachment AND EXISTS (SELECT 1 FROM file pd WHERE pd.id = {alias}.parent_id "
            "AND pd.filetype_group IN ('document', 'table'))"
        ),
    }
    if filters.found_in and set(filters.found_in) != set(found):
        conditions.append("(" + " OR ".join(found[way] for way in filters.found_in) + ")")
    return conditions


def structure_narrows(filters: ChunkFilters) -> bool:
    """Whether the filters keep few files (single filetypes, with attachments, nested only) rather than most."""
    return (
        bool(filters.filetypes)
        or bool(filters.has_attachments)
        or bool(filters.found_in and FoundIn.TOP_LEVEL not in filters.found_in)
    )


async def checked_texts(session: AsyncSession) -> list[str]:
    """Texts an analyst marked mentions checked (a few hundred at most; partial index)."""
    rows = await session.execute(
        sa_text("SELECT id FROM extracted_text WHERE date_mentions_checked IS NOT NULL ORDER BY id")
    )
    return list(rows.scalars())


async def structure_texts(session: AsyncSession, filters: ChunkFilters) -> tuple[list[str], bool] | None:
    """Content keys to keep (`False`) or drop (`True`) for the structure filters, whichever is short; None if unset.

    Kept: a visible copy meets them. Dropped: no visible copy does (the filters keep most files). Single
    filetypes count here too: chunk rows only know filetype groups.
    """
    params: dict = {}
    conditions = structure_conditions(filters, params)
    if filters.filetypes and (
        of_type := filetype_condition(filters.filetype_groups, filters.filetypes, params, alias="f", key="kept")
    ):
        conditions.append(of_type)
    if not conditions:
        return None
    meets = " AND ".join(conditions)
    scope = " AND ".join([has_chunks(), *copy_scope(filters, params)])
    if structure_narrows(filters):
        sql = f"SELECT DISTINCT {file_key()} FROM file f WHERE {scope} AND {meets}"
    else:
        sql = f"SELECT {file_key()} FROM file f WHERE {scope} GROUP BY 1 HAVING NOT bool_or({meets})"
    rows = await session.execute(sa_text(sql), params)
    return list(rows.scalars().all()), not structure_narrows(filters)


async def scope_filetype_groups(session: AsyncSession, filters: ChunkFilters) -> list[str]:
    """The groups a type filter reaches: its groups plus the groups of its single filetypes (chunk rows know groups)."""
    if not filters.filetypes:
        return list(filters.filetype_groups or [])
    rows = await session.execute(
        sa_text("SELECT DISTINCT filetype_group FROM file WHERE filetype = ANY(cast(:types AS text[]))"),
        {"types": list(filters.filetypes)},
    )
    return sorted({*(filters.filetype_groups or []), *(group for group in rows.scalars().all() if group)})


def party_exclusion_conditions(filters: ChunkFilters, params: dict, *, alias: str = "f") -> list[str]:
    """The copy is not from / not to any of the excluded senders / recipients (a person or their addresses)."""
    conditions = []
    for role, entity_ids in (("sender", filters.exclude_sent_from), ("recipient", filters.exclude_sent_to)):
        keys = [f"not_{role}_{index}" for index in range(len(entity_ids or []))]
        params.update(zip(keys, entity_ids or [], strict=True))
        if keys:
            identity = " UNION ".join(f"({identity_sql(key)})" for key in keys)
            conditions.append(
                f"{alias}.id NOT IN (SELECT m.file_id FROM mention m WHERE {ROLE_PATHS[role]} "
                f"AND m.entity_id IN ({identity}) AND m.file_id IS NOT NULL)"
            )
    return conditions


async def exclusion_texts(session: AsyncSession, filters: ChunkFilters) -> tuple[list[str], bool] | None:
    """Texts the exclusions keep (`False`) or drop (`True`), whichever list is short; None if none is set.

    Dropped: a text mentioning an excluded entity or value, or whose every visible copy is from / to an excluded
    sender / recipient (the shown copy is then checked per copy, so totals stay exact).
    """
    dropped: set[str] = set()
    if filters.exclude_entity_ids:
        dropped |= set(
            await texts_mentioning(
                session, entity_ids=list(filters.exclude_entity_ids), dataset_ids=filters.dataset_ids
            )
        )
    mentions = PostgresMentionRepository(session=session)
    for value in filters.exclude_mention_values or []:
        dropped |= set(await mentions.text_ids_for_values(dataset_ids=filters.dataset_ids, values=[value]))
    params: dict = {}
    if parties := party_exclusion_conditions(filters, params):
        scope = " AND ".join([has_chunks(), *copy_scope(filters, params)])
        rows = await session.execute(
            sa_text(f"SELECT {file_key()}, bool_or({' AND '.join(parties)}) FROM file f WHERE {scope} GROUP BY 1"),
            params,
        )
        kept: set[str] = set()
        for text_id, has_copy in rows.all():
            (kept if has_copy else dropped).add(text_id)
        kept -= dropped
        if len(kept) < len(dropped):
            return sorted(kept), False
    return (sorted(dropped), True) if dropped else None


async def passage_texts(session: AsyncSession, *, entity_ids: list[str], dataset_ids: list[str] | None) -> set[str]:
    """Texts with a passage mentioning any of the entities (span mentions only, not email headers)."""
    scope = "AND m.dataset_ids && cast(:ds AS text[])" if dataset_ids is not None else ""
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT c.text_id FROM mention m JOIN chunk c ON c.id = m.chunk_id "
            f"WHERE m.entity_id = ANY(cast(:ids AS text[])) {scope}"
        ),
        {"ids": entity_ids, "ds": dataset_ids},
    )
    return set(rows.scalars().all())


async def any_mention_lists(session: AsyncSession, filters: ChunkFilters) -> tuple[list[str], list[str]] | None:
    """With `mention_match` any: (texts with a passage mentioning one of the entities, texts with one of the values).

    The same places `all` looks: entities in the text, values anywhere. None unless matching any.
    """
    if filters.mention_match != MentionMatch.ANY or not (filters.entity_ids or filters.mention_values):
        return None
    entity_texts = (
        sorted(await passage_texts(session, entity_ids=list(filters.entity_ids), dataset_ids=filters.dataset_ids))
        if filters.entity_ids
        else []
    )
    mentions = PostgresMentionRepository(session=session)
    value_texts: set[str] = set()
    for value in filters.mention_values or []:
        value_texts |= set(
            await mentions.text_ids_for_values(
                dataset_ids=filters.dataset_ids, values=[value], provenance=filters.mention_provenance
            )
        )
    return entity_texts, sorted(value_texts)


def matches_all_mentions(filters: ChunkFilters) -> bool:
    """Whether `entity_ids` / `mention_values` are each required (rather than resolved to one any-of list)."""
    return filters.mention_match == MentionMatch.ALL


def copy_label_conditions(filters: ChunkFilters, params: dict, *, alias: str = "f") -> list[str]:
    """File type, content tags, source tags and message states one copy must match (excludes: must not)."""
    conditions = []
    if of_type := filetype_condition(filters.filetype_groups, filters.filetypes, params, alias=alias, key="copy"):
        conditions.append(of_type)
    conditions += structure_conditions(filters, params, alias=alias)
    conditions += party_exclusion_conditions(filters, params, alias=alias)
    if filters.tags:
        params["copy_tags"] = list(filters.tags)
        conditions.append(f"{alias}.tags ?| cast(:copy_tags AS text[])")
    for column, include, exclude in (
        ("source_tags", filters.source_tags, filters.exclude_source_tags),
        ("message_states", filters.message_states, filters.exclude_message_states),
    ):
        if include:
            params[f"copy_{column}"] = list(include)
            conditions.append(f"{alias}.{column} ?| cast(:copy_{column} AS text[])")
        if exclude:
            params[f"copy_exclude_{column}"] = list(exclude)
            conditions.append(f"NOT ({alias}.{column} ?| cast(:copy_exclude_{column} AS text[]))")
    return conditions


def has_copy_filter(filters: ChunkFilters) -> bool:
    """Whether any filter must hold on one copy: parties, dates, file type, content or source tags, states."""
    return bool(
        has_party_filter(filters)
        or filters.date_from
        or filters.date_to
        or filters.filetypes
        or filters.tags
        or filters.source_tags
        or filters.exclude_source_tags
        or filters.message_states
        or filters.exclude_message_states
        or filters.has_attachments is not None
        or filters.found_in
        or filters.exclude_sent_from
        or filters.exclude_sent_to
    )


def copy_conditions_sql(filters: ChunkFilters, params: dict, *, alias: str) -> str | None:
    """Every copy-level condition on `alias` (no scope), or None when nothing is filtered per copy."""
    conditions = [
        *copy_label_conditions(filters, params, alias=alias),
        *copy_conditions(filters, params, file_alias=alias),
    ]
    return " AND ".join(conditions) or None


async def party_addresses(session: AsyncSession, entity_ids: list[str]) -> list[str]:
    """The header addresses of these entities: their own and their `has_selector` selectors' normalized values."""
    rows = await session.execute(
        sa_text(
            "WITH identity AS (SELECT unnest(cast(:ids AS text[])) AS id UNION SELECT r.dst_entity_id "
            "FROM entity_relationship r WHERE r.src_entity_id = ANY(cast(:ids AS text[])) "
            "AND r.relationship_type = 'HAS_SELECTOR') "
            "SELECT DISTINCT lower(m.normalized_value) FROM mention m JOIN identity i ON i.id = m.entity_id "
            "WHERE m.field_path LIKE 'header.%' AND m.normalized_value IS NOT NULL "
            "UNION SELECT lower(e.display_name) FROM entity e JOIN identity i ON i.id = e.id "
            "WHERE e.entity_type = 'SELECTOR'"
        ),
        {"ids": entity_ids},
    )
    return sorted(rows.scalars().all())


async def exact_copy_texts(session: AsyncSession, filters: ChunkFilters, *, text_ids: list[str]) -> set[str]:
    """The subset of `text_ids` (content keys) with one visible copy meeting every copy-level filter at once."""
    if not text_ids:
        return set()
    params: dict = {"texts": text_ids}
    conditions = " AND ".join(
        [
            copies_of("texts"),
            *copy_scope(filters, params),
            copy_conditions_sql(filters, params, alias="f") or "true",
        ]
    )
    rows = await session.execute(sa_text(f"SELECT DISTINCT {file_key()} FROM file f WHERE {conditions}"), params)
    return set(rows.scalars().all())


@dataclass
class ShownCopy:
    """The copy a text's search hit shows, and how many copies / datasets the reader can see."""

    file_id: str
    filename: str
    filetype: str
    filetype_group: str
    metadata: dict
    tags: list[str] = field(default_factory=list)
    source_tags: list[str] = field(default_factory=list)
    message_states: list[str] = field(default_factory=list)
    copy_count: int = 1
    dataset_count: int = 1


async def shown_copies(session: AsyncSession, *, text_ids: list[str], filters: ChunkFilters) -> dict[str, ShownCopy]:
    """Per content key: the earliest visible copy passing the copy-level filters (else the earliest visible), with counts."""
    if not text_ids:
        return {}
    params: dict = {"texts": text_ids}
    scope = " AND ".join([copies_of("texts", alias="fl"), *copy_scope(filters, params, alias="fl")])
    passes = copy_conditions_sql(filters, params, alias="fl") or "true"
    rows = await session.execute(
        sa_text(
            f"""
            WITH picked AS (
                SELECT {file_key("fl")} AS content_key, count(*) AS copy_count,
                       count(DISTINCT fl.dataset_id) AS dataset_count,
                       (array_agg(fl.id ORDER BY ({passes}) DESC, fl.date_created, fl.id))[1] AS file_id
                FROM file fl WHERE {scope} GROUP BY 1
            )
            SELECT p.content_key, p.copy_count, p.dataset_count, f.id, f.filename, f.filetype, f.filetype_group,
                   f.tags, f.source_tags, f.message_states,
                   coalesce(f.metadata, '{{}}') || coalesce(t.metadata - 'tables' - 'document_structure', '{{}}') AS meta
            FROM picked p JOIN file f ON f.id = p.file_id LEFT JOIN extracted_text t ON t.id = f.text_id
            """
        ),
        params,
    )
    return {
        row.content_key: ShownCopy(
            file_id=row.id,
            filename=row.filename,
            filetype=row.filetype,
            filetype_group=row.filetype_group,
            metadata={"filename": row.filename, "filetype": row.filetype, **(row.meta or {})},
            tags=list(row.tags or []),
            source_tags=list(row.source_tags or []),
            message_states=list(row.message_states or []),
            copy_count=row.copy_count,
            dataset_count=row.dataset_count,
        )
        for row in rows.all()
    }


async def to_text_ids(session: AsyncSession, ids: list[str]) -> list[str]:
    """File ids and text ids (a mention's source is either) as the text ids they stand for."""
    if not ids:
        return []
    rows = await session.execute(
        sa_text(
            "SELECT text_id FROM file WHERE id = ANY(cast(:ids AS text[])) AND text_id IS NOT NULL "
            "UNION SELECT id FROM extracted_text WHERE id = ANY(cast(:ids AS text[]))"
        ),
        {"ids": ids},
    )
    return list(rows.scalars().all())


async def texts_mentioning(session: AsyncSession, *, entity_ids: list[str], dataset_ids: list[str] | None) -> list[str]:
    """Texts mentioning any of the entities: in a span, or in a copy's email headers / metadata."""
    scope = "AND m.dataset_ids && cast(:dataset_ids AS text[])" if dataset_ids is not None else ""
    rows = await session.execute(
        sa_text(
            "SELECT m.mentioned_id FROM mention m WHERE m.file_id IS NULL AND m.mentioned_type = 'EXTRACTED_TEXT' "
            f"AND m.entity_id = ANY(cast(:ids AS text[])) {scope} "
            "UNION SELECT f.text_id FROM mention m JOIN file f ON f.id = m.file_id "
            f"WHERE f.text_id IS NOT NULL AND m.entity_id = ANY(cast(:ids AS text[])) {scope}"
        ),
        {"ids": entity_ids, "dataset_ids": dataset_ids},
    )
    return list(rows.scalars().all())


def scored_chunk(
    row: Mapping[str, Any], score: float, mention_spans: list[MentionSpan], *, copy: ShownCopy | None
) -> ScoredDocumentTextChunk | ScoredEmailTextChunk:
    """Rebuild a Scored{Document,Email}TextChunk from a `chunk` row, shown through `copy` (None: no copy's fields)."""
    groups = list(row["filetype_groups"] or [])
    group = copy.filetype_group if copy else (groups[0] if groups else "document")
    meta = copy.metadata if copy else {}
    common: dict[str, Any] = dict(
        id=row["id"],
        text_id=row["text_id"],
        sha256=row.get("sha256"),
        dataset_ids=list(row["dataset_ids"] or []),
        filetype_groups=groups,
        file_id=copy.file_id if copy else None,
        filetype=copy.filetype if copy else None,
        copy_count=copy.copy_count if copy else 1,
        dataset_count=copy.dataset_count if copy else 1,
        chunk_index=row["chunk_index"],
        start_offset=row["start_offset"],
        end_offset=row["end_offset"],
        text=row["text"],
        is_summary=bool(row.get("is_summary")),
        generated_by=row.get("generated_by"),
        language=row.get("language"),
        text_translated=row.get("text_translated"),
        date_created=row["date_created"],
        score=score,
        mention_spans=mention_spans,
    )
    if group == "email":
        return ScoredEmailTextChunk(**common, **{k: v for k, v in meta.items() if k not in common})
    doc_meta = {k: v for k, v in meta.items() if k not in common and k not in {"tables", "document_structure"}}
    doc_meta.setdefault("filename", meta.get("title") or row["text_id"] or row.get("sha256"))
    return ScoredDocumentTextChunk(**common, **doc_meta, filetype_group="image" if group == "image" else "document")


def _result_shape(rows) -> ResultShape:
    """Content-date histogram and `filetype_group` mix of the candidate pool, counted per content key."""
    months: dict[str, set[str]] = {}
    groups: dict[str, set[str]] = {}
    for row in rows:
        for group in row["filetype_groups"] or ["document"]:
            groups.setdefault(group, set()).add(row["content_key"])
        if row["date_content"] is not None:
            months.setdefault(row["date_content"].strftime("%Y-%m"), set()).add(row["content_key"])
    return ResultShape(
        date_histogram=[MonthCount(month=month, files=len(texts)) for month, texts in sorted(months.items())],
        filetype_groups={group: len(texts) for group, texts in groups.items()},
        sample_size=len(rows),
    )


def _chunk(row: Mapping[Any, Any]) -> TextChunk:
    embedding = row.get("embedding")
    return TextChunk(
        id=row["id"],
        text_id=row["text_id"],
        sha256=row.get("sha256"),
        dataset_ids=list(row["dataset_ids"] or []),
        filetype_groups=list(row["filetype_groups"] or []),
        chunk_index=row["chunk_index"],
        start_offset=row["start_offset"],
        end_offset=row["end_offset"],
        text=row["text"],
        is_summary=bool(row.get("is_summary")),
        generated_by=row.get("generated_by"),
        language=row.get("language"),
        embedding=[float(x) for x in embedding.strip("[]").split(",")] if embedding else [],
        date_created=row["date_created"],
    )


class PostgresChunkRetrievalRepository(ChunkRetrievalRepository):
    def __init__(
        self,
        session: AsyncSession,
        *,
        text_ranker: str = "pg_search",
        graph_repo=None,
        graph_expand_entity_cap: int = 10_000,
    ):
        self.session = session
        self.text_ranker = text_ranker
        self.graph_repo = graph_repo
        self.graph_expand_entity_cap = graph_expand_entity_cap
        self.mentions = PostgresMentionRepository(session=session)
        self._value_texts: list[str] | None = None
        self._any_texts: list[str] | None = None
        self._any_lists: tuple[list[str], list[str]] | None = None
        self._exclusion_kept: list[str] | None = None
        self._all_entity_texts: list[str] | None = None
        self._group_texts: list[list[str]] = []
        self._expand_texts: list[str] | None = None
        self._structure_texts: list[str] | None = None
        self._checked_texts: list[str] | None = None
        self._dropped_texts: list[str] = []
        self._scope_groups: list[str] = []
        self._addresses: dict[str, list[str]] = {}
        self._scope_ids: list[str] = []
        self._is_whole_datasets = False
        self._wide_pool = False

    # ---- lifecycle -------------------------------------------------------

    async def _resolve_ranker(self) -> None:
        """Downgrade the configured ranker to one the database's installed extensions support."""
        if self.text_ranker not in _effective_rankers:
            rows = await self.session.execute(sa_text("SELECT extname FROM pg_extension"))
            _effective_rankers[self.text_ranker] = effective_text_ranker(
                self.text_ranker, installed={row[0] for row in rows}
            )
        self.text_ranker = _effective_rankers[self.text_ranker]

    def _tsv_sql(self, *, text_param: str) -> str:
        """SQL for `text_tsv`: only the core ranker (and the rungs that fall through to it) reads it."""
        return "NULL" if self.text_ranker == "pg_search" else f"to_tsvector('simple', unaccent(:{text_param}))"

    async def _index_exists(self, name: str) -> bool:
        row = await self.session.execute(sa_text("SELECT 1 FROM pg_class WHERE relname = :n"), {"n": name})
        return row.first() is not None

    async def estimated_row_count(self) -> int:
        """The planner's row estimate for `chunk` (instant, unlike `count(*)` on a large table)."""
        row = await self.session.execute(
            sa_text("SELECT GREATEST(reltuples, 0)::bigint FROM pg_class WHERE relname = 'chunk'")
        )
        return int(row.scalar() or 0)

    async def drop_search_indexes(self) -> None:
        """Drop the HNSW / tsvector / BM25 indexes before a bulk embed (rebuilt by `ensure_schema`)."""
        for name in _SEARCH_INDEXES:
            await self.session.execute(sa_text(f"DROP INDEX IF EXISTS {name}"))

    async def ensure_schema(self) -> None:
        """Create the vector / full-text search indexes on `chunk` if missing, and backfill `text_tsv` (idempotent)."""
        await self._resolve_ranker()
        if not await self._index_exists(_HNSW_INDEX):
            await execute_with_index_progress(
                await self.session.connection(),
                quantized_index_sql(_HNSW_INDEX, table="chunk", column="embedding", dims=CHUNK_EMBEDDING_DIMENSION),
                desc="Building vector index",
            )
            await self.session.commit()
            logger.info(f"created HNSW index {_HNSW_INDEX}")

        if self.text_ranker != "pg_search":
            filled = await self.session.execute(
                sa_text("UPDATE chunk SET text_tsv = to_tsvector('simple', unaccent(text)) WHERE text_tsv IS NULL")
            )
            await self.session.commit()
            if backfilled := affected_rows(filled):
                logger.info(f"backfilled text_tsv on {backfilled} chunks for the {self.text_ranker} ranker")

        if not await self._index_exists(_TSV_INDEX):
            await execute_with_index_progress(
                await self.session.connection(),
                f"CREATE INDEX {_TSV_INDEX} ON chunk USING gin (text_tsv)",
                desc="Building full-text index",
            )
            await self.session.commit()
            logger.info(f"created GIN index {_TSV_INDEX}")

        if self.text_ranker == "pg_search" and not await self._index_exists(_BM25_INDEX):
            try:
                await execute_with_index_progress(
                    await self.session.connection(),
                    BM25_INDEX_SQL,
                    desc="Building keyword index",
                )
                await self.session.commit()
                logger.info(f"created BM25 index {_BM25_INDEX} (pg_search, icu tokenizer)")
            except Exception as exc:  # noqa: BLE001 -- pg_search may be absent; search downgrades to core
                await self.session.rollback()
                logger.warning(f"could not create BM25 index ({exc.__class__.__name__}); keyword search uses core FTS")
                _effective_rankers["pg_search"] = "core"
                self.text_ranker = "core"
                await self.ensure_schema()

    # ---- writes --------------------------------------------------------

    async def upsert_chunks(self, chunks: list[TextChunk], *, include_embedding: bool = True) -> tuple[int, int]:
        """Insert/replace `chunk` rows keyed by `TextChunk.id`, with their text's `dataset_ids` from the start.

        `include_embedding=False` writes identity + span + text only, leaving `embedding` untouched.
        """
        if not chunks:
            return 0, 0
        await self._resolve_ranker()
        rows = [
            {
                "id": c.id,
                "text_id": c.text_id,
                "sha256": c.sha256,
                "dataset_ids": list(c.dataset_ids),
                "filetype_groups": list(c.filetype_groups),
                "chunk_index": c.chunk_index,
                "start_offset": c.start_offset,
                "end_offset": c.end_offset,
                "text": c.text,
                "is_summary": c.is_summary,
                "generated_by": c.generated_by,
                "language": c.language,
                "embedding": (str(list(c.embedding)) if c.embedding else None) if include_embedding else None,
                "date_content": _as_utc(getattr(c, "date_sent", None) or getattr(c, "date_content_created", None)),
            }
            for c in chunks
        ]
        embedding_set_clause = "embedding=EXCLUDED.embedding, " if include_embedding else ""
        await self.session.execute(
            sa_text(
                "INSERT INTO chunk (id,text_id,sha256,dataset_ids,filetype_groups,chunk_index,start_offset,end_offset,"
                "text,is_summary,generated_by,language,embedding,date_content,text_tsv) "
                "VALUES (:id,:text_id,:sha256,cast(:dataset_ids AS text[]),cast(:filetype_groups AS varchar[]),:chunk_index,"
                ":start_offset,:end_offset,:text,:is_summary,:generated_by,:language,:embedding,:date_content,"
                f"{self._tsv_sql(text_param='text')}) "
                "ON CONFLICT (id) DO UPDATE SET "
                f"text=EXCLUDED.text, text_tsv=EXCLUDED.text_tsv, {embedding_set_clause}"
                # a re-embed keeps the detected language unless the text itself changed
                "language=CASE WHEN chunk.text = EXCLUDED.text THEN COALESCE(EXCLUDED.language, chunk.language) "
                "ELSE EXCLUDED.language END, "
                # ... and its English (built from the old text otherwise; translation re-runs it)
                "text_translated=CASE WHEN chunk.text = EXCLUDED.text THEN chunk.text_translated END, "
                "translation_ids=CASE WHEN chunk.text = EXCLUDED.text THEN chunk.translation_ids ELSE '{}' END, "
                "generated_by=EXCLUDED.generated_by, "
                "end_offset=EXCLUDED.end_offset, dataset_ids=EXCLUDED.dataset_ids, "
                "filetype_groups=EXCLUDED.filetype_groups"
            ),
            rows,
        )
        await self.refresh_copy_fields(sorted({c.text_id for c in chunks if c.text_id}))
        sha256s = sorted({c.sha256 for c in chunks if c.sha256})
        if sha256s:
            await content_datasets(self.session, sha256s=sha256s)
        return len(rows), 0

    async def upsert_chunk_spans(self, chunks: list[TextChunk]) -> tuple[int, int]:
        """Write identity + span + text only (no embedding) -- see `upsert_chunks`."""
        return await self.upsert_chunks(chunks, include_embedding=False)

    async def bulk_index(self, chunks: list[TextChunk], show_progress: bool = False) -> tuple[int, int]:
        """Alias for `upsert_chunks` (embed-pipeline drop-in)."""
        return await self.upsert_chunks(chunks)

    async def delete_by_text_ids(self, text_ids: list[str]) -> int:
        """Delete these texts' chunks (their summaries are kept). Caller commits."""
        res = await self.session.execute(
            sa_text("DELETE FROM chunk WHERE text_id = ANY(cast(:t AS text[])) AND NOT is_summary"), {"t": text_ids}
        )
        return affected_rows(res)

    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete the text chunks of the texts only this dataset holds; summaries survive."""
        res = await self.session.execute(
            sa_text("DELETE FROM chunk WHERE dataset_ids = ARRAY[cast(:d AS text)] AND NOT is_summary"),
            {"d": dataset_id},
        )
        return affected_rows(res)

    async def delete_text_chunks(self) -> int:
        """Delete every text chunk in every dataset; summaries survive."""
        res = await self.session.execute(sa_text("DELETE FROM chunk WHERE NOT is_summary"))
        return affected_rows(res)

    async def detach_dataset(self, dataset_id: str) -> int:
        """Take a dataset off every chunk, deleting the ones it alone held (as the dataset-delete trigger does)."""
        params = {"d": dataset_id}
        res = await self.session.execute(
            sa_text("DELETE FROM chunk WHERE dataset_ids = ARRAY[cast(:d AS text)]"), params
        )
        await self.session.execute(
            sa_text(
                "UPDATE chunk SET dataset_ids = array_remove(dataset_ids, cast(:d AS text)) "
                "WHERE dataset_ids @> ARRAY[cast(:d AS text)]"
            ),
            params,
        )
        return affected_rows(res)

    async def text_ids_with_chunks(self, text_ids: list[str]) -> set[str]:
        """The subset of `text_ids` already chunked (embedded once for every copy)."""
        if not text_ids:
            return set()
        rows = await self.session.execute(
            sa_text("SELECT DISTINCT text_id FROM chunk WHERE text_id = ANY(cast(:t AS text[])) AND NOT is_summary"),
            {"t": text_ids},
        )
        return set(rows.scalars().all())

    async def refresh_copy_fields(self, text_ids: list[str]) -> None:
        """Re-read the copy-level filter fields (dates, addresses, source tags, states) and datasets of these texts.

        One set-wise pass (`cipher_content_datasets`); rewrites only rows that changed. Caller commits.
        """
        await content_datasets(self.session, text_ids=text_ids)

    async def add_filetype_group(self, text_ids: list[str], *, filetype_group: str) -> None:
        """Note that a copy of another `filetype_group` holds these texts (rare: rewrites only rows missing it)."""
        if text_ids:
            await self.session.execute(
                sa_text(
                    "UPDATE chunk SET filetype_groups = array_append(filetype_groups, cast(:g AS varchar)) "
                    "WHERE text_id = ANY(cast(:t AS text[])) AND NOT cast(:g AS varchar) = ANY(filetype_groups)"
                ),
                {"t": text_ids, "g": filetype_group},
            )

    async def summary_for(self, *, content_key: str) -> TextChunk | None:
        """The summary chunk of a content key (a text, or the bytes of a file without text), if one was written."""
        row = (
            (
                await self.session.execute(
                    sa_text(
                        "SELECT id, text_id, sha256, dataset_ids, filetype_groups, chunk_index, start_offset, "
                        "end_offset, text, is_summary, generated_by, language, date_created FROM chunk "
                        "WHERE (text_id = :t OR sha256 = :t) AND is_summary LIMIT 1"
                    ),
                    {"t": content_key},
                )
            )
            .mappings()
            .one_or_none()
        )
        return _chunk(row) if row else None

    async def upsert_summary(
        self,
        *,
        text_id: str | None,
        sha256: str | None = None,
        text: str,
        generated_by: str | None,
        embedding: list[float] | None = None,
    ) -> str:
        """Write (or replace) a summary chunk, in its content's datasets. Returns its id. Caller commits.

        On the text when the file has one (`text_id`), else on its bytes (`sha256`): every copy shares it.
        """
        key = content_key(text_id=text_id, sha256=sha256)
        chunk_id = chunk_id_for(text_id=key, chunk_index=SUMMARY_CHUNK_INDEX, start_offset=0)
        await self._resolve_ranker()
        if text_id is None:
            await self.session.execute(
                sa_text(
                    "INSERT INTO chunk (id,sha256,dataset_ids,filetype_groups,chunk_index,start_offset,end_offset,"
                    "text,is_summary,generated_by,embedding,text_tsv) "
                    "SELECT :id, cast(:s AS text), '{}', "
                    "array(SELECT DISTINCT f.filetype_group FROM file f WHERE f.sha256 = cast(:s AS text) "
                    "AND f.text_id IS NULL "
                    f"ORDER BY 1), :i, 0, 0, :body, true, :m, CAST(:e AS vector), {self._tsv_sql(text_param='body')} "
                    "ON CONFLICT (id) DO UPDATE SET text=EXCLUDED.text, text_tsv=EXCLUDED.text_tsv, "
                    "generated_by=EXCLUDED.generated_by, embedding=EXCLUDED.embedding, date_created=now()"
                ),
                {
                    "id": chunk_id,
                    "s": sha256,
                    "i": SUMMARY_CHUNK_INDEX,
                    "body": text,
                    "m": generated_by,
                    "e": str(list(embedding)) if embedding else None,
                },
            )
            await content_datasets(self.session, sha256s=[key])
            return chunk_id
        await self.session.execute(
            sa_text(
                "INSERT INTO chunk (id,text_id,dataset_ids,filetype_groups,chunk_index,start_offset,end_offset,"
                "text,is_summary,generated_by,embedding,text_tsv) "
                "SELECT :id, t.id, t.dataset_ids, "
                "array(SELECT DISTINCT f.filetype_group FROM file f WHERE f.text_id = t.id ORDER BY 1), "
                f":i, 0, 0, :body, true, :m, CAST(:e AS vector), {self._tsv_sql(text_param='body')} "
                "FROM extracted_text t WHERE t.id = :t "
                "ON CONFLICT (id) DO UPDATE SET text=EXCLUDED.text, text_tsv=EXCLUDED.text_tsv, "
                "generated_by=EXCLUDED.generated_by, embedding=EXCLUDED.embedding, date_created=now()"
            ),
            {
                "id": chunk_id,
                "t": text_id,
                "i": SUMMARY_CHUNK_INDEX,
                "body": text,
                "m": generated_by,
                "e": str(list(embedding)) if embedding else None,
            },
        )
        return chunk_id

    async def summaries_missing_embedding(self, dataset_id: str, limit: int = 500) -> list[tuple[str, str]]:
        """(chunk id, text) of a dataset's summary chunks not embedded yet."""
        rows = await self.session.execute(
            sa_text(
                "SELECT id, text FROM chunk WHERE dataset_ids @> ARRAY[cast(:d AS text)] AND is_summary "
                "AND embedding IS NULL LIMIT :n"
            ),
            {"d": dataset_id, "n": limit},
        )
        return [(r.id, r.text) for r in rows]

    async def set_embedding(self, chunk_id: str, embedding: list[float]) -> None:
        """Fill one chunk's embedding. Caller commits."""
        await self.session.execute(
            sa_text("UPDATE chunk SET embedding = CAST(:e AS vector) WHERE id = :i"),
            {"e": str(list(embedding)), "i": chunk_id},
        )

    async def texts_for(self, text_ids: list[str], *, missing_language: bool = True) -> list[tuple[str, str, str]]:
        """(text id, chunk id, chunk text) of these texts' chunks, summaries excluded; only undetected by default."""
        rows = await self.session.execute(
            sa_text(
                "SELECT text_id, id, text FROM chunk WHERE text_id = ANY(cast(:t AS text[])) AND NOT is_summary"
                + (" AND language IS NULL" if missing_language else "")
                + " ORDER BY text_id, chunk_index"
            ),
            {"t": text_ids},
        )
        return [(r.text_id, r.id, r.text) for r in rows]

    async def set_languages(self, languages: dict[str, str | None]) -> None:
        """Set `chunk.language` (ISO 639-1, `None` = unknown) by chunk id. Caller commits."""
        if languages:
            await self.session.execute(
                sa_text(
                    "UPDATE chunk SET language = v.language FROM "
                    "(SELECT unnest(CAST(:ids AS text[])) AS id, unnest(CAST(:languages AS text[])) AS language) v "
                    "WHERE chunk.id = v.id"
                ),
                {"ids": list(languages), "languages": list(languages.values())},
            )

    async def language_facets(
        self, *, dataset_ids: list[str] | None, precounted: bool = True
    ) -> list[SourceValueCount]:
        """Each detected passage language with the number of texts in it, most first.

        `precounted`: the dataset profiles' counts when current (see `search_facets`), else counted here.
        """
        if precounted:
            stored = await precounted_search_facets(
                self.session,
                dataset_ids=dataset_ids,
                kind=FacetKind.LANGUAGES,
                order=lambda facet: (-facet["file_count"], facet["value"]),
            )
            if stored is not None:
                return [SourceValueCount(**facet) for facet in stored]
        rows = await self.session.execute(
            sa_text(
                "SELECT language, count(DISTINCT text_id) AS file_count FROM chunk "
                "WHERE language IS NOT NULL AND NOT is_summary"
                + (" AND dataset_ids && cast(:d AS text[])" if dataset_ids is not None else "")
                + " GROUP BY language ORDER BY file_count DESC, language"
            ),
            {"d": dataset_ids} if dataset_ids is not None else {},
        )
        return [SourceValueCount(value=r.language, file_count=r.file_count) for r in rows]

    async def languages_for_file(self, file_id: str) -> dict[str, int]:
        """A file's languages (ISO 639-1) by characters of text in each, largest first; unknown text is left out."""
        rows = await self.session.execute(
            sa_text(
                "SELECT c.language, sum(length(c.text)) AS chars FROM file f JOIN chunk c ON c.text_id = f.text_id "
                "WHERE f.id = :f AND NOT c.is_summary AND c.language IS NOT NULL "
                "GROUP BY c.language ORDER BY chars DESC"
            ),
            {"f": file_id},
        )
        return {r.language: r.chars for r in rows}

    async def spans_for_text(self, text_id: str) -> list[ChunkSpan]:
        """Every chunk id + span of a text, by offset."""
        rows = (
            await self.session.execute(
                sa_text(
                    "SELECT id, start_offset, end_offset FROM chunk WHERE text_id = :t AND NOT is_summary "
                    "ORDER BY start_offset"
                ),
                {"t": text_id},
            )
        ).all()
        return [ChunkSpan(chunk_id=r.id, start_offset=r.start_offset, end_offset=r.end_offset) for r in rows]

    async def spans_for_file(self, file_id: str) -> list[ChunkSpan]:
        """Every chunk id + span of a file's text, by offset."""
        text_id = await self.session.scalar(sa_text("SELECT text_id FROM file WHERE id = :f"), {"f": file_id})
        return await self.spans_for_text(text_id) if text_id else []

    async def chunks_for_text(self, text_id: str) -> list[TextChunk]:
        """A text's chunks with text + embedding, in reading order (not part of the search path)."""
        rows = (
            (
                await self.session.execute(
                    sa_text(
                        "SELECT id, text_id, dataset_ids, filetype_groups, chunk_index, start_offset, end_offset, "
                        "text, is_summary, generated_by, language, date_created, embedding::text AS embedding "
                        "FROM chunk WHERE text_id = :t AND NOT is_summary ORDER BY chunk_index"
                    ),
                    {"t": text_id},
                )
            )
            .mappings()
            .all()
        )
        return [_chunk(row) for row in rows]

    # ---- search -------------------------------------------------------

    def _index_scope(self, q: RetrievalQuery, p: dict) -> str:
        """Filters on the chunk row itself, safe alongside the primary index (incl. pg_search) and GIN-indexed.

        Copy-level filters read the union over the text's copies here (`sender_addresses`, `source_tags`,
        date range, ...); `exact_copy_texts` then checks one copy meets them all, on the shortlist.
        """
        f = q.filters
        parts = ["true"]
        self._scope_ids = []
        if f.dataset_ids is not None and len(f.dataset_ids) == 1:
            # A literal so a per-dataset partial vector index can be picked.
            parts.append(f"c.dataset_ids @> {text_array_literal(list(f.dataset_ids))}")
            self._scope_ids = list(f.dataset_ids)
        elif f.dataset_ids is not None:
            parts.append("c.dataset_ids && cast(:dataset_ids AS text[])")
            p["dataset_ids"] = list(f.dataset_ids)
            self._scope_ids = list(f.dataset_ids)
        dataset_parts = len(parts)
        if self._scope_groups:
            parts.append("c.filetype_groups && cast(:ftgs AS varchar[])")
            p["ftgs"] = self._scope_groups
        if f.languages:
            parts.append("c.language = ANY(cast(:languages AS text[]))")
            p["languages"] = list(f.languages)
        if f.file_id:
            parts.append(
                "(c.text_id = (SELECT fl.text_id FROM file fl WHERE fl.id = :fid) "
                "OR c.sha256 = (SELECT fl.sha256 FROM file fl WHERE fl.id = :fid AND fl.text_id IS NULL))"
            )
            p["fid"] = f.file_id
        if f.date_from:
            p["range_from"] = datetime.combine(f.date_from, time(), tzinfo=UTC)
            parts.append("c.date_content_max >= :range_from")
        if f.date_to:
            p["range_before"] = datetime.combine(f.date_to + timedelta(days=1), time(), tzinfo=UTC)
            parts.append("c.date_content_min < :range_before")
        for key, addresses in self._addresses.items():
            p[key] = addresses
            if key.startswith("participant"):
                parts.append(
                    f"(c.sender_addresses && cast(:{key} AS text[]) OR c.recipient_addresses && cast(:{key} AS text[]))"
                )
            else:
                column = "sender_addresses" if key == "from_addresses" else "recipient_addresses"
                parts.append(f"c.{column} && cast(:{key} AS text[])")
        for column, include, exclude in (
            ("source_tags", f.source_tags, f.exclude_source_tags),
            ("message_states", f.message_states, f.exclude_message_states),
        ):
            if include:
                p[f"row_{column}"] = list(include)
                parts.append(f"c.{column} && cast(:row_{column} AS text[])")
            if exclude:
                p[f"row_exclude_{column}"] = list(exclude)
                parts.append(f"NOT (c.{column}_all && cast(:row_exclude_{column} AS text[]))")
        # Pre-resolved mention lists: short ones narrow the candidates here, long ones are checked in Stage B
        # (pg_search rejects an equivalent `IN (SELECT ... FROM mention)` once lists grow). Dropped texts come
        # off a kept list here rather than as `NOT ANY` beside it: pg_search with both stalls for minutes,
        # uninterruptibly (a long `NOT ANY` is a per-row linear scan).
        kept = [
            (key, texts) for key, texts in self._text_lists(q) if texts is not None and len(texts) <= STAGE_A_TEXT_LIMIT
        ]
        dropped = set(self._dropped_texts)
        for key, texts in kept:
            p[key] = [text_id for text_id in texts if text_id not in dropped] if dropped else texts
            parts.append(chunk_key_in(key))
        if dropped and not kept:
            p["dropped_texts"] = self._dropped_texts
            parts.append("NOT (coalesce(c.text_id, c.sha256) = ANY(cast(:dropped_texts AS text[])))")
        self._is_whole_datasets = len(parts) == dataset_parts
        return " AND ".join(parts)

    def _text_lists(self, q: RetrievalQuery) -> list[tuple[str, list[str] | None]]:
        f = q.filters
        return [
            ("value_texts", self._value_texts if f.mention_values and matches_all_mentions(f) else None),
            ("any_texts", self._any_texts),
            ("all_entity_texts", self._all_entity_texts),
            ("exclusion_kept", self._exclusion_kept),
            *((f"group_texts_{i}", texts) for i, texts in enumerate(self._group_texts)),
            ("expand_texts", self._expand_texts if q.graph_expand else None),
            ("structure_texts", self._structure_texts),
            ("checked_texts", self._checked_texts),
        ]

    def _long_lists_sql(self, q: RetrievalQuery, p: dict) -> list[str]:
        """The pre-resolved text lists too long for Stage A, checked on the candidate pool."""
        out = []
        for key, texts in self._text_lists(q):
            if texts is not None and len(texts) > STAGE_A_TEXT_LIMIT:
                p[key] = texts
                out.append(chunk_key_in(key))
        return out

    @staticmethod
    def _mentioned_chunks_sql(f, p: dict) -> str | None:  # noqa: ANN001 -- ChunkFilters
        """Chunks mentioning every listed entity and an entity / selector type of each list (as `_mention_sql`).

        Uncorrelated, for browse: one pass over the matching mentions instead of a per-chunk `EXISTS`.
        """
        lists = [
            ("entity_type", f.entity_types),
            ("selector_type", f.selector_types),
            ("selector_subtype", f.selector_subtypes),
        ]
        all_ids = f.entity_ids if matches_all_mentions(f) else None  # any-of: resolved to `any_texts`
        if not all_ids and not any(values for _, values in lists):
            return None
        wanted, having = [], []
        if all_ids:
            p["browse_entity_ids"] = list(all_ids)
            p["browse_entity_n"] = len(set(all_ids))
            wanted.append("m.entity_id = ANY(cast(:browse_entity_ids as text[]))")
            having.append(
                "count(DISTINCT m.entity_id) FILTER (WHERE m.entity_id = ANY(cast(:browse_entity_ids as text[]))) "
                "= :browse_entity_n"
            )
        kinds = []  # entity types and selector types: any of, like filetype groups and filetypes
        for field_name, values in lists:
            if values:
                key = f"browse_{field_name}"
                p[key] = [v.upper() for v in values]  # mention enum cols store member NAMES
                condition = f"m.{field_name} = ANY(cast(:{key} as text[]))"
                wanted.append(condition)
                if field_name == "selector_subtype":
                    having.append(f"bool_or({condition})")
                else:
                    kinds.append(condition)
        if kinds:
            having.append(f"bool_or({' OR '.join(kinds)})")
        scope = ""
        if f.dataset_ids is not None:
            p["mention_dataset_ids"] = list(f.dataset_ids)
            scope = " AND m.dataset_ids && cast(:mention_dataset_ids AS text[])"
        return (
            f"SELECT m.chunk_id FROM mention m WHERE m.chunk_id IS NOT NULL{scope} AND ({' OR '.join(wanted)}) "
            f"GROUP BY m.chunk_id HAVING {' AND '.join(having)}"
        )

    def _mention_sql(self, q: RetrievalQuery, p: dict) -> list[str]:
        f = q.filters
        out: list[str] = self._long_lists_sql(q, p)
        if f.entity_ids and self._any_lists is not None:
            # any-of: the passage mentions one of the entities, or the file has one of the values
            p["any_entity_ids"] = list(f.entity_ids)
            either = ["EXISTS (SELECT 1 FROM mention m WHERE m.chunk_id = c.id AND m.entity_id = ANY(:any_entity_ids))"]
            if self._any_lists[1]:
                p["any_value_texts"] = self._any_lists[1]
                either.append(chunk_key_in("any_value_texts"))
            out.append(f"({' OR '.join(either)})")
        if f.entity_ids and matches_all_mentions(f):
            p["entity_ids"] = list(f.entity_ids)
            out.append(
                "NOT EXISTS (SELECT unnest(cast(:entity_ids as text[])) EXCEPT "
                "SELECT m.entity_id FROM mention m WHERE m.chunk_id = c.id AND m.entity_id IS NOT NULL)"
            )
        kinds = []  # entity types and selector types: any of, like filetype groups and filetypes
        for field_name, vals in (
            ("entity_type", f.entity_types),
            ("selector_type", f.selector_types),
            ("selector_subtype", f.selector_subtypes),
        ):
            if vals:
                key = f"m_{field_name}"
                p[key] = [v.upper() for v in vals]  # mention enum cols store member NAMES
                condition = f"m.{field_name} = ANY(:{key})"
                if field_name == "selector_subtype":
                    out.append(f"EXISTS (SELECT 1 FROM mention m WHERE m.chunk_id = c.id AND {condition})")
                else:
                    kinds.append(condition)
        if kinds:
            out.append(f"EXISTS (SELECT 1 FROM mention m WHERE m.chunk_id = c.id AND ({' OR '.join(kinds)}))")
        return out

    def _keyword_predicate(self, p: dict, *, exact: bool) -> str:
        """Words matched as typed: any of them (BM25-ranked), or all of them in order when `exact`.

        A chunk's English (`text_translated`) counts too, so an English query finds translated files;
        under the core ranker it is part of `text_tsv`. Under pg_search the dataset scope is also a
        term inside the BM25 index (a top-N scan instead of checking each match's row).
        """
        if self.text_ranker == "pg_search":
            ops = "###" if exact else "|||"
            words = f"(c.text {ops} :kw OR c.text_translated {ops} :kw)"
            if not self._scope_ids:
                return words
            p["scope_terms"] = self._scope_ids
            return (
                f"{words} AND c.id @@@ paradedb.term_set(terms => ARRAY("
                "SELECT paradedb.term('dataset_ids', d) FROM unnest(cast(:scope_terms AS text[])) d))"
            )
        p["kw_tsq"] = p["kw"]
        return f"c.text_tsv @@ {self._tsquery(exact=exact)}"

    def _keyword_score(self, *, exact: bool) -> str:
        if self.text_ranker == "pg_search":
            return "paradedb.score(c.id)"
        return f"ts_rank_cd(c.text_tsv, {self._tsquery(exact=exact)})"

    @staticmethod
    def _tsquery(*, exact: bool) -> str:
        """The query as a tsquery in its language's config (`simple` when unknown)."""
        return (
            f"{'phraseto' if exact else 'plainto'}_tsquery(coalesce(:kw_lang,'simple')::regconfig, unaccent(:kw_tsq))"
        )

    async def _texts_mentioning(self, *, entity_ids: list[str], dataset_ids: list[str] | None) -> list[str]:
        """Texts mentioning any of the entities: in a span, or in a copy's email headers / metadata."""
        return await texts_mentioning(self.session, entity_ids=entity_ids, dataset_ids=dataset_ids)

    async def _resolve_expand(self, q: RetrievalQuery) -> None:
        """Walk the graph from the seeds, then resolve to the texts that involve the expansion.

        A text involves an entity when it mentions it, or one of its copies has it as an email's
        sender/recipient (header mentions are per copy). `seed_names` add the texts mentioning those names.
        """
        self._expand_texts = None
        if not q.graph_expand or self.graph_repo is None:
            return
        g = q.graph_expand
        ids = set(g.seed_entity_ids)
        for seed in g.seed_entity_ids:
            graph = await self.graph_repo.traverse(
                start_entity_id=seed,
                max_depth=g.max_depth,
                min_weight=g.min_weight,
                relationship_types=g.relationship_types,
                limit=self.graph_expand_entity_cap,
            )
            ids |= {n.id for n in graph.nodes}
        expanded = list(ids)[: self.graph_expand_entity_cap]
        texts = set(await self._texts_mentioning(entity_ids=expanded, dataset_ids=q.filters.dataset_ids))
        for name in g.seed_names:
            sources = await self.mentions.file_ids_for_values(dataset_ids=q.filters.dataset_ids, values=[name])
            texts |= set(await to_text_ids(self.session, sources))
        self._expand_texts = list(texts)

    async def _mention_spans(
        self, *, chunk_ids: list[str], entity_ids: list[str] | None, mention_values: list[str] | None
    ) -> dict[str, list[MentionSpan]]:
        """The filtered entities'/values' mention offsets per chunk -- the "why it matched" marks.

        Matched by offset containment rather than `mention.chunk_id`, which is unset until backfilled.
        """
        if not chunk_ids or not (entity_ids or mention_values):
            return {}
        rows = await self.session.execute(
            sa_text(
                "SELECT DISTINCT c.id, m.entity_id, m.normalized_value, m.start_offset, m.end_offset "
                "FROM chunk c JOIN mention m ON m.mentioned_id = c.text_id AND m.mentioned_type = 'EXTRACTED_TEXT' "
                "AND m.start_offset >= c.start_offset AND m.start_offset < c.end_offset "
                "WHERE c.id = ANY(cast(:chunk_ids as text[])) AND m.end_offset IS NOT NULL "
                "AND (m.entity_id = ANY(cast(:entity_ids as text[])) "
                "OR m.normalized_value = ANY(cast(:values as text[]))) ORDER BY m.start_offset"
            ),
            {
                "chunk_ids": chunk_ids,
                "entity_ids": list(entity_ids or []),
                "values": [*(mention_values or []), *(normalize_name(v) for v in mention_values or [])],
            },
        )
        entity_set = set(entity_ids or [])
        spans: dict[str, list[MentionSpan]] = {}
        for chunk_id, entity_id, normalized_value, start_offset, end_offset in rows.all():
            spans.setdefault(chunk_id, []).append(
                MentionSpan(
                    entity_id=entity_id if entity_id in entity_set else None,
                    normalized_value=None if entity_id in entity_set else normalized_value,
                    start_offset=start_offset,
                    end_offset=end_offset,
                )
            )
        return spans

    async def _resolve_mention_filters(self, query: RetrievalQuery) -> None:
        """Resolve the mention and copy filters to text lists, and widen the pool when one is checked late."""
        f = query.filters
        self._value_texts = None
        self._any_lists = await any_mention_lists(self.session, f)
        # every entity: texts with a passage mentioning each (the passage check itself stays in `_mention_sql`),
        # so candidates -- and keyword counts -- start from those texts, not the first matches of a common word
        self._all_entity_texts = None
        if f.entity_ids and matches_all_mentions(f):
            each = [
                await passage_texts(self.session, entity_ids=[entity_id], dataset_ids=f.dataset_ids)
                for entity_id in dict.fromkeys(f.entity_ids)
            ]
            self._all_entity_texts = sorted(set.intersection(*each))
        self._any_texts = sorted({*self._any_lists[0], *self._any_lists[1]}) if self._any_lists else None
        if f.mention_values and matches_all_mentions(f):
            sources = await self.mentions.file_ids_for_values(
                dataset_ids=f.dataset_ids, values=f.mention_values, provenance=f.mention_provenance
            )
            self._value_texts = await to_text_ids(self.session, sources)
        self._group_texts = [
            await self._texts_mentioning(entity_ids=group, dataset_ids=f.dataset_ids) for group in f.entity_groups or []
        ]
        self._scope_groups = await scope_filetype_groups(self.session, f)
        structured = await structure_texts(self.session, f)
        self._structure_texts = structured[0] if structured and not structured[1] else None
        excluded = await exclusion_texts(self.session, f)
        self._exclusion_kept = excluded[0] if excluded and not excluded[1] else None
        # Looked up here and passed as a list: pg_search segfaults on a subquery inside its search.
        checked = await checked_texts(self.session) if f.is_mentions_checked is not None else []
        self._checked_texts = checked if f.is_mentions_checked else None
        self._dropped_texts = sorted(
            {
                *(structured[0] if structured and structured[1] else []),
                *(excluded[0] if excluded and excluded[1] else []),
                *(checked if f.is_mentions_checked is False else []),
            }
        )
        self._addresses = {}
        for key, entity_ids in (("from_addresses", f.sent_from), ("to_addresses", f.sent_to)):
            if entity_ids:
                self._addresses[key] = await party_addresses(self.session, list(entity_ids))
        for index, participant in enumerate(f.participants or []):
            self._addresses[f"participant_addresses_{index}"] = await party_addresses(self.session, [participant])
        self._wide_pool = any(
            texts is not None and len(texts) > STAGE_A_TEXT_LIMIT for _, texts in self._text_lists(query)
        )

    async def _candidates_sql(
        self,
        q: RetrievalQuery,
        p: dict,
        *,
        scope: str,
        mode: RetrievalMode,
        has_text: bool,
        has_vec: bool,
        pool: int,
    ) -> tuple[str, str]:
        """Stage A -- candidates (id, score), and the browse filter (for its count; "" otherwise).

        Only index-safe scope filters here: pg_search rejects a custom-scan query with correlated mention
        subqueries. Browse is the one exception: there's no @@@/kNN predicate to protect, so the mention
        filters apply directly, resolved to a chunk-id list first (one index-driven scan of `mention`).
        """
        if not has_text and not has_vec:
            browse_where = " AND ".join([scope, *self._long_lists_sql(q, p)])
            if mentioned := self._mentioned_chunks_sql(q.filters, p):
                browse_where += f" AND c.id IN ({mentioned})"
            # Newest content first (email date_sent / document authored date), not ingest time.
            return (
                f"SELECT c.id, (:pool - row_number() OVER (ORDER BY c.date_content DESC NULLS LAST, "
                f"c.date_created DESC))::float AS score FROM chunk c WHERE {browse_where} "
                f"ORDER BY c.date_content DESC NULLS LAST, c.date_created DESC LIMIT :pool"
            ), browse_where
        keyword = (
            (
                f"SELECT c.id, {self._keyword_score(exact=q.exact_match)} AS score FROM chunk c "
                f"WHERE {scope} AND {self._keyword_predicate(p, exact=q.exact_match)} ORDER BY score DESC LIMIT :pool"
            )
            if has_text
            else ""
        )
        if mode == RetrievalMode.KEYWORD:
            return keyword, ""
        nearest = await self._nearest_sql(p, scope=scope, pool=pool)
        if mode == RetrievalMode.HYBRID and has_text:  # RRF of the two candidate orderings
            return (
                f"SELECT COALESCE(kw.id, sem.id) AS id, "
                f"COALESCE(1.0/({_RRF_K}+kw.r),0) + COALESCE(1.0/({_RRF_K}+sem.r),0) AS score "
                f"FROM (SELECT id, row_number() OVER (ORDER BY score DESC) AS r FROM ({keyword}) k) kw "
                f"FULL OUTER JOIN (SELECT id, row_number() OVER (ORDER BY distance) AS r FROM ({nearest}) n) sem "
                "ON kw.id = sem.id"
            ), ""
        return f"SELECT id, 1 - distance AS score FROM ({nearest}) n", ""

    async def _nearest_sql(
        self,
        p: dict,
        *,
        scope: str,
        pool: int,
        oversample: int = CHUNK_OVERSAMPLE,
        max_scan_tuples: int = MAX_SCAN_TUPLES,
    ) -> str:
        """The `pool` chunks in scope nearest the query (id, distance), by the path the scope's size calls for.

        `p["max_distance"]` (from `min_similarity`) drops anything farther. A small scope is ranked exactly; datasets with their own partial HNSW index walk those; otherwise the
        shared index, with iterative scan walking on until enough rows pass the filters. The graph is over
        binary codes; its shortlist is re-ranked exactly (`postgres/vectors.py`).
        """
        path = await vector_path(self.session, table="chunk", scope_sql=scope, params=p, dataset_ids=self._scope_ids)
        distance = "c.embedding <=> CAST(:qvec AS vector)"
        ranked = f"SELECT c.id, {distance} AS distance FROM chunk c WHERE {scope} AND c.embedding IS NOT NULL"
        if "max_distance" in p:  # `min_similarity`: cosine similarity, as Elasticsearch's kNN `similarity`
            ranked += f" AND {distance} <= :max_distance"
        if path == VectorPath.EXACT:
            return f"{ranked} ORDER BY distance LIMIT :pool"
        p["candidates"] = pool * oversample
        await self.session.execute(sa_text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        await self.session.execute(sa_text(f"SET LOCAL hnsw.ef_search = {min(1000, max(40, p['candidates']))}"))
        await self.session.execute(sa_text(f"SET LOCAL hnsw.max_scan_tuples = {max_scan_tuples}"))
        scopes = [scope]
        if path == VectorPath.PARTIAL:
            # One walk per dataset's own index: each scope repeats that index's predicate as a literal.
            scopes = [f"{scope} AND c.dataset_ids @> {text_array_literal([d])}" for d in self._scope_ids]
            if self._is_whole_datasets:
                # Postgres underrates the cost of comparing vectors, and on a mid-sized dataset (76k chunks) compares
                # every one instead of walking its index: 580 ms, 160 ms this way. Undone after the statement.
                await self.session.execute(sa_text("SET LOCAL enable_bitmapscan = off"))
        shortlist = " UNION ALL ".join(
            "("
            + candidates_sql(
                table="chunk",
                alias="c",
                column="embedding",
                dims=CHUNK_EMBEDDING_DIMENSION,
                scope=one,
                query_param="qvec",
            )
            + ")"
            for one in scopes
        )
        return f"{ranked} AND c.id IN ({shortlist}) ORDER BY distance LIMIT :pool"

    async def search(self, query: RetrievalQuery) -> PaginatedFileSearchResponse:
        """Rank chunks (keyword / semantic / hybrid / browse), filter, group by text."""
        await self._resolve_ranker()
        await self._resolve_expand(query)
        await self._resolve_mention_filters(query)
        # a filter whose texts were looked up and none qualify (e.g. "with attachments" on a dataset without any,
        # or "checked" with none checked yet): nothing can match, and searching anyway scans every hit
        if any(texts == [] for _, texts in self._text_lists(query)):
            return PaginatedFileSearchResponse(
                total=0, total_is_exact=True, page=query.page, limit=query.limit, data=[], shape=None
            )
        # asyncpg reuses prepared statements; after 5 runs Postgres switches to a generic plan,
        # which keeps the dataset filter out of the pg_search scan (~8x slower, 37 -> 293 ms).
        await self.session.execute(sa_text("SET LOCAL plan_cache_mode = force_custom_plan"))
        p: dict = {}
        has_text = bool(query.text and query.text.strip())
        has_vec = query.embedding is not None
        mode = RetrievalMode.KEYWORD if query.exact_match and has_text else query.mode
        if mode == RetrievalMode.KEYWORD and not has_text:
            mode = RetrievalMode.SEMANTIC if has_vec else RetrievalMode.HYBRID  # browse
        if mode in (RetrievalMode.SEMANTIC, RetrievalMode.HYBRID) and not has_vec:
            mode = RetrievalMode.KEYWORD

        if has_text:
            p["kw"] = (query.text or "").strip()
            p["kw_lang"] = query.query_language
        if has_vec:
            p["qvec"] = str(list(query.embedding or []))  # pgvector accepts '[...]'::vector via asyncpg
            if query.min_similarity is not None:
                p["max_distance"] = 1.0 - query.min_similarity
        browse = not has_text and not has_vec
        pool = max(_MIN_POOL, (query.offset + query.limit) * 10) * (_WIDE_POOL_FACTOR if self._wide_pool else 1)
        copy_filtered = has_copy_filter(query.filters)
        dropped = 0
        for widened in (False, True):
            p["pool"] = pool
            scope = self._index_scope(query, p)
            cand, browse_where = await self._candidates_sql(
                query, p, scope=scope, mode=mode, has_text=has_text, has_vec=has_vec, pool=pool
            )
            # Stage B -- refine candidates by the mention filters (plain joins on the pool, no pg_search).
            # Already applied directly for browse.
            mention_parts = [] if browse else self._mention_sql(query, p)
            refine_where = (" WHERE " + " AND ".join(mention_parts)) if mention_parts else ""
            # MATERIALIZED: hybrid's id is a COALESCE, and under row-level security a join on an expression can't
            # use the primary key (two full scans of `chunk`, 10 s for a non-admin on 700k chunks).
            sql = (
                f"WITH cand AS MATERIALIZED ({cand}), "
                f"refined AS (SELECT cand.id, cand.score FROM cand JOIN chunk c ON c.id = cand.id{refine_where}) "
                f"SELECT {_CHUNK_COLUMNS}, refined.score AS score "
                "FROM refined JOIN chunk c ON c.id = refined.id ORDER BY refined.score DESC"
            )
            rows = (await self.session.execute(sa_text(sql), p)).mappings().all()
            if has_vec:
                await self.session.execute(sa_text("SET LOCAL enable_bitmapscan = on"))
            by_text: dict[str, list[dict]] = {}
            for r in rows:
                by_text.setdefault(r["content_key"], []).append(dict(r))
            if not copy_filtered:
                break
            # The on-row fields are unions over the copies: keep the texts where one copy meets every
            # copy-level filter at once (from Bob to Alice must not match Bob->John + Mary->Alice).
            passing = await exact_copy_texts(self.session, query.filters, text_ids=list(by_text))
            dropped = len(by_text) - len(passing)
            by_text = {text_id: chunks for text_id, chunks in by_text.items() if text_id in passing}
            if widened or len(rows) < pool or dropped <= _EXACT_DROP_SHARE * (len(passing) + dropped):
                break
            pool *= _WIDE_POOL_FACTOR

        ordered = sorted(by_text.items(), key=lambda kv: max(c["score"] for c in kv[1]), reverse=True)
        if query.sort_by == ChunkSortField.DATE and not browse:
            # The best `pool` matches, newest content first; undated last (browse is already in date order).
            def newest(kv):
                dates = [c["date_content"] for c in kv[1] if c["date_content"] is not None]
                return (bool(dates), max(dates, default=None) or datetime.min.replace(tzinfo=UTC))

            ordered.sort(key=newest, reverse=True)
        total = len(ordered)
        total_is_exact = browse or (mode == RetrievalMode.KEYWORD and has_text)
        if mode == RetrievalMode.KEYWORD and has_text and (refine_where or len(rows) >= pool):
            # The pool didn't hold every match: count texts with a keyword match that pass the
            # filters, over the first `_KEYWORD_COUNT_CAP` matches. Otherwise `total` is already exact.
            p["count_cap"] = _KEYWORD_COUNT_CAP
            matched_chunks, total = (
                await self.session.execute(
                    sa_text(
                        f"WITH matched AS (SELECT c.id FROM chunk c WHERE {scope} "
                        f"AND {self._keyword_predicate(p, exact=query.exact_match)} LIMIT :count_cap) "
                        f"SELECT (SELECT count(*) FROM matched), count(DISTINCT coalesce(c.text_id, c.sha256)) FROM matched "
                        f"JOIN chunk c ON c.id = matched.id{refine_where}"
                    ),
                    p,
                )
            ).one()
            total_is_exact = matched_chunks < _KEYWORD_COUNT_CAP
        elif browse:
            # The pool is the newest `pool` *chunks*, so counting its texts undercounts; count every one admitted.
            total = (
                await self.session.execute(
                    sa_text(f"SELECT count(DISTINCT coalesce(c.text_id, c.sha256)) FROM chunk c WHERE {browse_where}"),
                    p,
                )
            ).scalar_one()
        if dropped and total > len(ordered):
            # Counted on the chunk row's copy unions: a ceiling, since some texts have no single copy matching.
            total_is_exact = False
        page = ordered[query.offset : query.offset + query.limit]
        mention_spans = await self._mention_spans(
            chunk_ids=[cr["id"] for _, chunk_rows in page for cr in chunk_rows],
            entity_ids=query.filters.entity_ids,
            mention_values=query.filters.mention_values,
        )
        copies = await shown_copies(self.session, text_ids=[text_id for text_id, _ in page], filters=query.filters)

        results: list[FileSearchResult] = []
        for text_id, chunk_rows in page:
            copy = copies.get(text_id)
            if copy is None:  # no copy the reader can see (row-level security on `file`)
                continue
            if browse and query.filters.mention_values:
                # A value filter matches whole texts: show the passages holding the value, or the
                # opening chunk when it's only in a header / metadata field.
                chunk_rows = [cr for cr in chunk_rows if cr["id"] in mention_spans] or [
                    min(chunk_rows, key=lambda c: c["chunk_index"])
                ]
            chunk_rows.sort(key=lambda c: -c["score"])
            top = chunk_rows[0]
            capped = sorted(chunk_rows[:_MAX_CHUNKS_PER_TEXT], key=lambda c: c["chunk_index"])
            results.append(
                FileSearchResult(
                    file_id=copy.file_id,
                    top_score=float(top["score"]),
                    top_chunk_id=top["id"],
                    match_count=len(chunk_rows),
                    chunks=[scored_chunk(cr, cr["score"], mention_spans.get(cr["id"], []), copy=copy) for cr in capped],
                    tags=copy.tags,
                    source_tags=copy.source_tags,
                    message_states=copy.message_states,
                )
            )
        return PaginatedFileSearchResponse(
            total=total,
            total_is_exact=total_is_exact,
            page=query.page,
            limit=query.limit,
            data=results,
            shape=_result_shape(rows) if query.include_shape else None,
        )
