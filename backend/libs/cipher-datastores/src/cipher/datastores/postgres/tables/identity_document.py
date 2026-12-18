from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.tables.columns import dataset_ids_column


class IdentityDocumentTable(Base):
    """An identity document found in a dataset (`IdentityDocument`), one row per image (sha256 + page).

    Enum-valued columns (`document_type`, `mrz_format`, `sex`) store their values as plain strings.
    `fields` records each field's source and covering MRZ checks; `mrz_checks` every check with its
    position. Review state is boolean/date + who, like entities. See docs/proposals/identity-documents.md.
    """

    __tablename__ = "identity_document"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    dataset_ids: Mapped[list[str]] = dataset_ids_column()
    """Every dataset holding the image (maintained from `file`)."""
    sha256: Mapped[str] = mapped_column(String, nullable=False, index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    bounding_box: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    document_type: Mapped[str] = mapped_column(String, nullable=False)
    issuing_country: Mapped[str | None] = mapped_column(String, nullable=True)
    issuing_authority: Mapped[str | None] = mapped_column(String, nullable=True)
    document_number: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    personal_number: Mapped[str | None] = mapped_column(String, nullable=True)
    surname: Mapped[str | None] = mapped_column(String, nullable=True)
    given_names: Mapped[str | None] = mapped_column(String, nullable=True)
    surname_native: Mapped[str | None] = mapped_column(String, nullable=True)
    given_names_native: Mapped[str | None] = mapped_column(String, nullable=True)
    native_script: Mapped[str | None] = mapped_column(String, nullable=True)
    surname_mrz: Mapped[str | None] = mapped_column(String, nullable=True)
    given_names_mrz: Mapped[str | None] = mapped_column(String, nullable=True)
    is_name_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    nationality: Mapped[str | None] = mapped_column(String, nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    sex: Mapped[str | None] = mapped_column(String, nullable=True)
    place_of_birth: Mapped[str | None] = mapped_column(String, nullable=True)
    date_of_issue: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_of_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_specimen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))

    mrz_format: Mapped[str | None] = mapped_column(String, nullable=True)
    mrz: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_mrz_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    mrz_checks: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    mrz_repairs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    fields: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    model: Mapped[str | None] = mapped_column(String, nullable=True)

    face_id: Mapped[str | None] = mapped_column(String, ForeignKey("face.id", ondelete="SET NULL"), nullable=True)
    person_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("entity.id", ondelete="SET NULL"), nullable=True, index=True
    )

    is_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    corrected_by: Mapped[str | None] = mapped_column(String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    date_corrected: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_rejected: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        UniqueConstraint("sha256", "page_number", name="uq_identity_document_image"),
        Index("ix_identity_document_dataset_ids", "dataset_ids", postgresql_using="gin"),
    )
