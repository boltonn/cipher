"""Dataset-profile reads the API serves (the empty-query search briefing), independent of the backend.

Computing profiles stays on the Postgres class. `merge_profiles` combines stored profile rows, so every
backend merges them identically. See docs/global-search.md §6.
"""

from abc import ABC, abstractmethod
from collections import Counter
from itertools import zip_longest

from cipher.schemas.content.results import MonthCount
from cipher.schemas.ingestion.dataset_profile import DatasetProfile, ProfileCorrespondent, ProfileEntity

TOP_N = 200
IMAGE_SAMPLE_SIZE = 24


def merge_profiles(*, profiles: list[dict], dataset_ids: list[str]) -> DatasetProfile:
    """Stored profile rows of `dataset_ids` combined: counts summed, top lists re-ranked, images interleaved."""
    rows = sorted(profiles, key=lambda row: row["dataset_id"])
    profiled = {row["dataset_id"] for row in rows}
    months: Counter[str] = Counter()
    groups: Counter[str] = Counter()
    languages: Counter[str] = Counter()
    for row in rows:
        groups.update(row["filetype_group_counts"])
        languages.update(row["language_counts"])
        months.update({bucket["month"]: bucket["files"] for bucket in row["date_histogram"]})
    return DatasetProfile(
        dataset_ids=sorted(profiled),
        file_count=sum(row["file_count"] for row in rows),
        chunk_count=sum(row["chunk_count"] for row in rows),
        filetype_group_counts=dict(groups.most_common()),
        language_counts=dict(languages.most_common()),
        date_histogram=[MonthCount(month=month, files=files) for month, files in sorted(months.items())],
        top_people_orgs=_merge_entities(row["top_people_orgs"] for row in rows),
        top_selectors=_merge_entities(row["top_selectors"] for row in rows),
        top_places=_merge_entities(row["top_places"] for row in rows),
        top_correspondents=_merge_correspondents(row["top_correspondents"] for row in rows),
        image_sample_ids=_round_robin([row["image_sample_ids"] for row in rows])[:IMAGE_SAMPLE_SIZE],
        unprofiled_dataset_ids=sorted(set(dataset_ids) - profiled),
        date_computed=min((row["date_computed"] for row in rows), default=None),
    )


def _round_robin(lists: list[list[str]]) -> list[str]:
    """One from each dataset in turn, so a merged sample shows every dataset, not just the first."""
    return [item for group in zip_longest(*lists) for item in group if item is not None]


def _merge_entities(lists) -> list[ProfileEntity]:
    files: Counter[str] = Counter()
    first_seen: dict[str, dict] = {}
    for entities in lists:
        for entity in entities:
            files[entity["entity_id"]] += entity["files"]
            first_seen.setdefault(entity["entity_id"], entity)
    return [
        ProfileEntity.model_validate({**first_seen[entity_id], "files": count})
        for entity_id, count in files.most_common(TOP_N)
    ]


def _merge_correspondents(lists) -> list[ProfileCorrespondent]:
    emails: Counter[tuple[str, str]] = Counter()
    first_seen: dict[tuple[str, str], dict] = {}
    for edges in lists:
        for edge in edges:
            key = (edge["src_entity_id"], edge["dst_entity_id"])
            emails[key] += edge["emails"]
            first_seen.setdefault(key, edge)
    return [
        ProfileCorrespondent.model_validate({**first_seen[key], "emails": count})
        for key, count in emails.most_common(100)
    ]


class DatasetProfileRepository(ABC):
    """Precomputed per-dataset profiles."""

    @abstractmethod
    async def get_merged(self, *, dataset_ids: list[str] | None) -> DatasetProfile:
        """The profiles of `dataset_ids` (None: every dataset) combined."""
