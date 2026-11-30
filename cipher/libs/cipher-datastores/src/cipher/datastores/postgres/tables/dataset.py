from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Enum, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas.ingestion.dataset import DatasetKind

if TYPE_CHECKING:
    from cipher.datastores.postgres.tables.file import FileTable
    from cipher.datastores.postgres.tables.user import UserTable


class DatasetTable(Base):
    """Dataset table model for Postgres."""

    __tablename__ = "dataset"

    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=False
    )
    """When the row last changed (set by the `cipher_touch` trigger); read models sync from it."""

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    date_created: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    date_last_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    date_staged: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kind: Mapped[DatasetKind] = mapped_column(
        Enum(DatasetKind, native_enum=False), nullable=False, default=DatasetKind.FILES, server_default="FILES"
    )
    is_discoverable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Relationships
    files: Mapped[list["FileTable"]] = relationship(back_populates="dataset", cascade="all, delete-orphan")
    users: Mapped[list["UserTable"]] = relationship(
        secondary="user_dataset_access",
        back_populates="datasets",
    )
