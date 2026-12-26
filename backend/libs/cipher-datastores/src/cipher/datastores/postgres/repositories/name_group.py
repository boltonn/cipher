"""Keep `name_group` (the Resolve queue counted ahead of time) in step with `mention`.

A trigger on `mention` marks touched names stale (`tables/changes.py`);
`refresh_name_groups` recounts them. A recount races a concurrent mention write only through
`date_mentions_changed`: a name marked after the recount started stays stale.
"""

from collections.abc import Awaitable, Callable

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.datastores.postgres.tables.name_group import NameGroupTable
from cipher.schemas.graph.mention import HIDEABLE_SOURCE_TAGS

_RECOUNT_SQL = """
WITH k AS (
    SELECT * FROM unnest(CAST(:dataset_ids AS text[]), CAST(:names AS text[])) AS k(dataset_id, normalized_value)
),
m AS (
    SELECT m.id, k.dataset_id, m.normalized_value, m.surface_text, coalesce(m.file_id, m.mentioned_id) AS file_id,
           m.field_path, m.context, m.extractor,
           -- visible: a copy in this dataset that carries no hideable source tag
           EXISTS (
               SELECT 1 FROM file f
               WHERE (f.id = m.file_id OR (m.file_id IS NULL AND f.text_id = m.mentioned_id))
                 AND f.dataset_id = k.dataset_id AND NOT coalesce(f.source_tags ?| CAST(:hideable AS text[]), false)
           ) AS v
    FROM k
    -- `= ANY`, not `@>`: the GIN index on dataset_ids matches every unresolved mention of a large dataset per name
    JOIN mention m ON m.normalized_value = k.normalized_value AND k.dataset_id = ANY(m.dataset_ids)
    WHERE m.entity_id IS NULL AND m.entity_attribute = 'name'
),
agg AS (
    SELECT dataset_id, normalized_value,
        mode() WITHIN GROUP (ORDER BY surface_text) AS surface,
        count(*) AS mention_count,
        count(DISTINCT file_id) AS file_count,
        coalesce(bool_or(field_path LIKE 'header.%'), false) AS is_correspondent,
        min(context COLLATE "C") AS sample_context,
        (array_agg(surface_text ORDER BY context COLLATE "C", id))[1] AS sample_surface,
        mode() WITHIN GROUP (ORDER BY surface_text) FILTER (WHERE v) AS visible_surface,
        count(*) FILTER (WHERE v) AS visible_mention_count,
        count(DISTINCT file_id) FILTER (WHERE v) AS visible_file_count,
        coalesce(bool_or(field_path LIKE 'header.%') FILTER (WHERE v), false) AS visible_is_correspondent,
        min(context COLLATE "C") FILTER (WHERE v) AS visible_sample_context,
        (array_agg(surface_text ORDER BY context COLLATE "C", id) FILTER (WHERE v))[1] AS visible_sample_surface,
        coalesce(array_agg(DISTINCT extractor) FILTER (WHERE extractor IS NOT NULL), '{}') AS extractors
    FROM m GROUP BY dataset_id, normalized_value
),
gone AS (
    DELETE FROM name_group g USING k
    WHERE g.dataset_id = k.dataset_id AND g.normalized_value = k.normalized_value
      AND g.date_mentions_changed < statement_timestamp()
      AND NOT EXISTS (SELECT 1 FROM agg a WHERE a.dataset_id = k.dataset_id AND a.normalized_value = k.normalized_value)
)
INSERT INTO name_group AS g (
    dataset_id, normalized_value, surface, mention_count, file_count, is_correspondent, sample_context, sample_surface,
    visible_surface, visible_mention_count, visible_file_count, visible_is_correspondent, visible_sample_context,
    visible_sample_surface, extractors, is_stale, date_updated, date_mentions_changed
)
SELECT agg.*, false, now(), statement_timestamp() FROM agg
ON CONFLICT (dataset_id, normalized_value) DO UPDATE SET
    surface = EXCLUDED.surface, mention_count = EXCLUDED.mention_count, file_count = EXCLUDED.file_count,
    is_correspondent = EXCLUDED.is_correspondent, sample_context = EXCLUDED.sample_context,
    sample_surface = EXCLUDED.sample_surface, visible_surface = EXCLUDED.visible_surface,
    visible_mention_count = EXCLUDED.visible_mention_count, visible_file_count = EXCLUDED.visible_file_count,
    visible_is_correspondent = EXCLUDED.visible_is_correspondent,
    visible_sample_context = EXCLUDED.visible_sample_context, visible_sample_surface = EXCLUDED.visible_sample_surface,
    extractors = EXCLUDED.extractors, is_stale = g.date_mentions_changed >= statement_timestamp(), date_updated = now()
"""


async def stale_name_count(session: AsyncSession, *, dataset_ids: list[str]) -> int:
    """How many names in these datasets wait for a recount."""
    return (
        await session.execute(
            text("SELECT count(*) FROM name_group WHERE is_stale AND dataset_id = ANY(:ids)"), {"ids": dataset_ids}
        )
    ).scalar_one()


async def refresh_name_groups(
    session: AsyncSession,
    *,
    dataset_ids: list[str],
    batch_size: int = 2000,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Recount every stale name in these datasets, `checkpoint` after each batch. Returns how many."""
    done = 0
    bar = tqdm(total=await stale_name_count(session, dataset_ids=dataset_ids), desc="Recounting names", unit=" name")
    while True:
        keys = (
            await session.execute(
                select(NameGroupTable.dataset_id, NameGroupTable.normalized_value)
                .where(NameGroupTable.dataset_id.in_(dataset_ids), NameGroupTable.is_stale)
                .limit(batch_size)
            )
        ).all()
        if not keys:
            bar.close()
            return done
        await session.execute(
            text(_RECOUNT_SQL),
            {
                "dataset_ids": [k.dataset_id for k in keys],
                "names": [k.normalized_value for k in keys],
                "hideable": list(HIDEABLE_SOURCE_TAGS),
            },
        )
        if checkpoint is not None:
            await checkpoint()
        done += len(keys)
        bar.update(len(keys))
        if len(keys) < batch_size:
            bar.close()
            return done
