"""Column shapes shared by several tables."""

from sqlalchemy import Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column


def dataset_ids_column() -> Mapped[list[str]]:
    """Every dataset holding the content a row belongs to; filter with `dataset_ids @> ARRAY[...]` (GIN-indexed)."""
    return mapped_column(ARRAY(Text), nullable=False, default=list, server_default=text("'{}'"))
