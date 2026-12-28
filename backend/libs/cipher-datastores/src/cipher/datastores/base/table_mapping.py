"""Table-mapping reads and writes the API uses, independent of the backend that stores them.

See analytics/pytabular/README.md and docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.ingestion.table_mapping import (
    OTHER_FIELD,
    TableMapping,
    TableMappingDetail,
    TableMappingRecord,
    TableMappingStatus,
    TableMappingSummary,
    TableView,
)


def mapping_summary(
    record: TableMappingRecord, *, file_count: int, rows_estimate: int, emitted_file_count: int
) -> TableMappingSummary:
    """A mapping as listed: its layout's shape, the files using it and how many were emitted."""
    mapping = record.mapping
    return TableMappingSummary(
        id=record.id,
        dataset_id=record.dataset_id,
        fingerprint=record.fingerprint,
        sheet=mapping.sheet,
        format=mapping.format,
        headers=[c.header for c in mapping.columns],
        column_count=len(mapping.columns),
        typed_column_count=sum(1 for c in mapping.columns if c.field_type != OTHER_FIELD),
        slot_count=len(mapping.slots),
        edge_count=sum(1 for e in mapping.edges if e.is_enabled),
        file_count=file_count,
        rows_estimate=rows_estimate,
        emitted_file_count=emitted_file_count,
        status=TableMappingStatus.VERIFIED if record.is_verified else TableMappingStatus.NEEDS_REVIEW,
        verified_by=record.verified_by,
        date_verified=record.date_verified,
        date_updated=record.date_updated,
    )


class TableMappingRepository(ABC):
    """Mappings from a table's header layout to entities and relationships."""

    @abstractmethod
    async def detail(self, mapping_id: str) -> TableMappingDetail | None:
        """A mapping with its files."""

    @abstractmethod
    async def for_table(
        self, sha256: str, *, dataset_ids: list[str] | None, dataset_id: str | None = None
    ) -> TableView | None:
        """A table by content hash: one of its files (in `dataset_id` if given) and each of its sheets' mapping."""

    @abstractmethod
    async def list_summaries(self, *, dataset_ids: list[str] | None) -> list[TableMappingSummary]:
        """Every mapping in the datasets (None: all), unverified first, then most recently changed."""

    @abstractmethod
    async def get(self, mapping_id: str) -> TableMappingRecord | None:
        """One mapping by id."""

    @abstractmethod
    async def save(self, mapping_id: str, *, mapping: TableMapping) -> TableMappingRecord | None:
        """Replace a mapping after an edit; any edit clears verification."""

    @abstractmethod
    async def set_verified(self, mapping_id: str, *, user_id: str | None) -> TableMappingRecord | None:
        """Mark a mapping verified by `user_id` (from the session, never the request)."""
