"""Keep `entity_evidence` (each entity's mentions counted ahead of time) in step with `mention`.

A trigger on `mention` marks touched (dataset, entity) rows stale (`tables/changes.py`);
`refresh_entity_evidence` recounts them. As with `name_group`, a row marked after a recount started stays stale.
"""

from collections.abc import Awaitable, Callable

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.entity_evidence import EntityEvidenceTable
from cipher.schemas.graph.mention import HIDEABLE_SOURCE_TAGS

INLINE_RECOUNT_LIMIT = 500
"""A page recounts first when at most this many rows are stale (an analyst's edits); more wait for a run."""

_RECOUNT_SQL = """
WITH k AS (
    SELECT * FROM unnest(CAST(:dataset_ids AS text[]), CAST(:entity_ids AS text[])) AS k(dataset_id, entity_id)
),
agg AS (
    -- `file_count` counts sources: a text (however many copies hold it) or a copy for copy-level evidence
    SELECT k.dataset_id, m.entity_id,
        count(*) AS mention_count,
        count(DISTINCT coalesce(m.file_id, m.mentioned_id)) AS file_count,
        coalesce(bool_or(m.field_path LIKE 'header.%'), false) AS is_correspondent,
        count(*) FILTER (WHERE v) AS visible_mention_count,
        count(DISTINCT coalesce(m.file_id, m.mentioned_id)) FILTER (WHERE v) AS visible_file_count,
        coalesce(bool_or(m.field_path LIKE 'header.%') FILTER (WHERE v), false) AS visible_is_correspondent,
        coalesce(array_agg(DISTINCT m.extractor) FILTER (WHERE m.extractor IS NOT NULL), '{}') AS extractors
    FROM k
    -- `= ANY`, not `@>`: the GIN index on dataset_ids matches every mention of a large dataset per entity
    JOIN mention m ON m.entity_id = k.entity_id AND k.dataset_id = ANY(m.dataset_ids),
    LATERAL (
        SELECT EXISTS (
            SELECT 1 FROM file f
            WHERE (f.id = m.file_id OR (m.file_id IS NULL AND f.text_id = m.mentioned_id))
              AND f.dataset_id = k.dataset_id AND NOT coalesce(f.source_tags ?| CAST(:hideable AS text[]), false)
        ) AS v
    ) visible
    GROUP BY k.dataset_id, m.entity_id
),
gone AS (
    DELETE FROM entity_evidence e USING k
    WHERE e.dataset_id = k.dataset_id AND e.entity_id = k.entity_id AND e.date_mentions_changed < statement_timestamp()
      AND NOT EXISTS (SELECT 1 FROM agg a WHERE a.dataset_id = k.dataset_id AND a.entity_id = k.entity_id)
)
INSERT INTO entity_evidence AS e (
    dataset_id, entity_id, mention_count, file_count, is_correspondent,
    visible_mention_count, visible_file_count, visible_is_correspondent, extractors, is_stale, date_updated,
    date_mentions_changed
)
SELECT agg.*, false, now(), statement_timestamp() FROM agg
ON CONFLICT (dataset_id, entity_id) DO UPDATE SET
    mention_count = EXCLUDED.mention_count, file_count = EXCLUDED.file_count,
    is_correspondent = EXCLUDED.is_correspondent, visible_mention_count = EXCLUDED.visible_mention_count,
    visible_file_count = EXCLUDED.visible_file_count, visible_is_correspondent = EXCLUDED.visible_is_correspondent,
    extractors = EXCLUDED.extractors, is_stale = e.date_mentions_changed >= statement_timestamp(), date_updated = now()
"""


async def stale_evidence_count(session: AsyncSession, *, dataset_ids: list[str] | None) -> int:
    """How many (dataset, entity) rows wait for a recount (every dataset when `dataset_ids` is None)."""
    return (
        await session.execute(
            text(
                "SELECT count(*) FROM entity_evidence WHERE is_stale "
                "AND (CAST(:ids AS text[]) IS NULL OR dataset_id = ANY(:ids))"
            ),
            {"ids": dataset_ids},
        )
    ).scalar_one()


async def refresh_entity_evidence(
    session: AsyncSession,
    *,
    dataset_ids: list[str] | None,
    batch_size: int = 5000,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Recount every stale row in these datasets (all when None), `checkpoint` after each batch. Returns how many."""
    done = 0
    e = EntityEvidenceTable
    while True:
        keys = (
            await session.execute(
                select(e.dataset_id, e.entity_id)
                .where(e.is_stale, *([e.dataset_id.in_(dataset_ids)] if dataset_ids is not None else []))
                .limit(batch_size)
            )
        ).all()
        if not keys:
            return done
        await session.execute(
            text(_RECOUNT_SQL),
            {
                "dataset_ids": [k.dataset_id for k in keys],
                "entity_ids": [k.entity_id for k in keys],
                "hideable": list(HIDEABLE_SOURCE_TAGS),
            },
        )
        if checkpoint is not None:
            await checkpoint()
        done += len(keys)
        if len(keys) < batch_size:
            return done
