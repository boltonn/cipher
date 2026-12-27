"""The search page's filter counts, precounted on `dataset_profile.search_facets` by `cipher profile-dataset`.

Counting them live takes seconds on a large dataset (every file, chunk or mention), so the profile stores each
dataset's counts and the facet queries read them while they are current: no pipeline step on any requested
dataset has finished (or is still running) since the profile was computed. Analyst edits don't start a step,
so they show at the next profile. Several datasets' counts are summed (a text held by two of them counts twice).
"""

from collections.abc import Callable, Sequence
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.schemas.ingestion.run_plan import DATASET_PROFILE_RUN


class FacetKind(StrEnum):
    """One filter's counts on the profile, and the fields that tell its choices apart."""

    SOURCE_TAGS = "source_tags"
    MESSAGE_STATES = "message_states"
    FILETYPES = "filetypes"
    ATTACHMENT_FILETYPES = "attachment_filetypes"
    MENTION_TYPES = "mention_types"
    LANGUAGES = "languages"


_KEYS = {
    FacetKind.SOURCE_TAGS: ("value",),
    FacetKind.MESSAGE_STATES: ("value",),
    FacetKind.FILETYPES: ("filetype_group", "filetype"),
    FacetKind.ATTACHMENT_FILETYPES: ("filetype_group", "filetype"),
    FacetKind.MENTION_TYPES: ("entity_type", "selector_type"),
    FacetKind.LANGUAGES: ("value",),
}

# One row per requested dataset: its stored counts of `kind` (NULL when it has no profile or none stored yet)
# and whether no step has changed it since (a stopped step's changes end at its last heartbeat).
_STORED_SQL = """
SELECT d.id, p.search_facets -> :kind AS facets,
       p.date_computed >= coalesce((
           SELECT max(CASE WHEN r.status IN ('running', 'cancelling') THEN 'infinity'::timestamptz
                           ELSE coalesce(r.date_completed, r.date_heartbeat, r.date_started) END)
           FROM enrichment_run r
           WHERE r.dataset_id = d.id AND r.date_started IS NOT NULL AND r.enrichment_type <> :profile_run
       ), '-infinity'::timestamptz) AS is_current
FROM dataset d LEFT JOIN dataset_profile p ON p.dataset_id = d.id
WHERE cast(:ids AS text[]) IS NULL OR d.id = ANY(cast(:ids AS text[]))
"""


async def precounted_search_facets(
    session: AsyncSession, *, dataset_ids: Sequence[str] | None, kind: FacetKind, order: Callable[[dict], Any]
) -> list[dict] | None:
    """`kind`'s stored counts over `dataset_ids` (None: every dataset), or None when any is missing or outdated.

    One dataset's counts come back in their stored order; several are summed, then sorted by `order`.
    """
    rows = (
        await session.execute(
            text(_STORED_SQL),
            {
                "kind": str(kind),
                "ids": None if dataset_ids is None else list(dataset_ids),
                "profile_run": DATASET_PROFILE_RUN,
            },
        )
    ).all()
    if any(facets is None or not is_current for _, facets, is_current in rows):
        return None
    if len(rows) == 1:
        return rows[0].facets
    keys, totals = _KEYS[kind], {}
    count_field = "text_count" if kind == FacetKind.MENTION_TYPES else "file_count"
    for _, facets, _ in rows:
        for facet in facets:
            key = tuple(facet.get(name) for name in keys)
            totals[key] = totals.get(key, 0) + facet[count_field]
    return sorted(
        ({**dict(zip(keys, key, strict=True)), count_field: count} for key, count in totals.items()), key=order
    )
