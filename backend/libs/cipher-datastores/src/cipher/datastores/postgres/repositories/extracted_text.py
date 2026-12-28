from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import and_, delete, exists, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.extracted_text import ExtractedTextRepository
from cipher.datastores.postgres.lookups import files_where
from cipher.datastores.postgres.repositories.correspondence import content_date_sql
from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.postgres.tables.chunk import ChunkTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import any_of, contains_pattern, strip_null_bytes
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.email import ConversationEmail, ConversationEmailText, EmailMetadata
from cipher.schemas.content.extraction import (
    FILE_PAGE_FIELDS,
    TEXT_COLUMNS,
    ExtractedText,
    ExtractedTextCreate,
    TextExtractor,
    split_metadata,
    text_id_for,
)
from cipher.schemas.graph.mention import MAX_COPIES
from cipher.schemas.ingestion.file import FileCopy

_MAX_CONVERSATION_TEXT_CHARS: Final[int] = 20_000
_MAX_CONVERSATION_EMAILS: Final[int] = 500


def to_schema(text_row: ExtractedTextTable, file_row: FileTable) -> ExtractedText:
    """A text as seen through one copy: the copy's metadata merged with what was derived from the text."""
    text_columns = {key: getattr(text_row, column) for key, column in TEXT_COLUMNS.items()}
    own_pages = {key: value for key in FILE_PAGE_FIELDS if (value := (file_row.metadata_ or {}).get(key)) is not None}
    metadata = None
    if text_row.metadata_ is not None or file_row.metadata_ is not None:
        metadata = {
            **(file_row.metadata_ or {}),
            **(text_row.metadata_ or {}),
            **{key: value for key, value in text_columns.items() if value is not None},
            **own_pages,
        }
    columns = {
        column.key: getattr(text_row, column.key)
        for column in ExtractedTextTable.__mapper__.column_attrs
        if column.key not in TEXT_COLUMNS.values()
    }
    return ExtractedText.model_validate({**columns, "metadata": metadata, "file_id": file_row.id})


async def content_datasets(session: AsyncSession, *, text_ids: Sequence[str] = (), sha256s: Sequence[str] = ()) -> None:
    """Recompute `dataset_ids` on these texts and bytes (and what is derived from them) from the files holding them."""
    if text_ids or sha256s:
        await session.execute(
            text("SELECT cipher_content_datasets(cast(:text_ids AS text[]), cast(:sha256s AS text[]))"),
            {"text_ids": list(text_ids), "sha256s": list(sha256s)},
        )


class PostgresExtractedTextRepository(ExtractedTextRepository):
    """Postgres datastore implementation using SQLAlchemy."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_file_id(self, file_id: str) -> ExtractedText | None:
        """The text of a file, seen through that file, if it has been extracted."""
        return (await self.get_by_file_ids([file_id])).get(file_id)

    async def get_by_file_ids(self, file_ids: list[str]) -> dict[str, ExtractedText]:
        """Texts keyed by file id, each seen through that file, for the subset of `file_ids` extracted."""
        if not file_ids:
            return {}
        rows = await self.session.execute(
            select(ExtractedTextTable, FileTable)
            .join(FileTable, FileTable.text_id == ExtractedTextTable.id)
            .where(any_of(FileTable.id, file_ids))
        )
        return {file_row.id: to_schema(text_row, file_row) for text_row, file_row in rows.all()}

    async def get_by_id(self, text_id: str) -> ExtractedText | None:
        """A text seen through its earliest copy the session can see."""
        row = (
            await self.session.execute(
                select(ExtractedTextTable, FileTable)
                .join(FileTable, FileTable.text_id == ExtractedTextTable.id)
                .where(ExtractedTextTable.id == text_id)
                .order_by(FileTable.date_created, FileTable.id)
                .limit(1)
            )
        ).first()
        return to_schema(*row) if row else None

    async def set_mentions_checked(self, *, text_id: str, is_checked: bool, reviewed_by: str) -> None:
        """Mark (or unmark) every mention in a text as right -- a checked text is gold / retraining data.

        Checking also counts as correcting (pipeline re-runs keep its mentions); unchecking leaves that alone.

        Args:
            text_id: The text, shared by every copy of it.
            is_checked: True once its mentions are right, whether or not any needed fixing.
            reviewed_by: The user marking it.
        """
        values = (
            {
                "date_mentions_checked": datetime.now(UTC),
                "is_mentions_corrected": True,
                "mentions_reviewed_by": reviewed_by,
            }
            if is_checked
            else {"date_mentions_checked": None}
        )
        await self.session.execute(
            update(ExtractedTextTable)
            .where(ExtractedTextTable.id == text_id)
            .values(**values, date_last_updated=ExtractedTextTable.date_last_updated)
        )

    async def get_text_ids(self, file_ids: list[str]) -> dict[str, str]:
        """`file_id -> text_id` for the subset of `file_ids` that have a text."""
        if not file_ids:
            return {}
        rows = await self.session.execute(
            select(FileTable.id, FileTable.text_id).where(
                any_of(FileTable.id, file_ids), FileTable.text_id.is_not(None)
            )
        )
        return {file_id: text_id for file_id, text_id in rows.all()}

    async def get_copies(self, text_id: str, dataset_ids: frozenset[str] | None = None) -> list[str]:
        """The files holding this text, oldest first, limited to `dataset_ids` (None: all)."""
        query = select(FileTable.id).where(FileTable.text_id == text_id).order_by(FileTable.date_created, FileTable.id)
        if dataset_ids is not None:
            query = query.where(FileTable.dataset_id.in_(dataset_ids))
        return list((await self.session.scalars(query)).all())

    async def get_copy_cards(
        self, *, text_ids: list[str], dataset_ids: frozenset[str] | None
    ) -> dict[str, list[FileCopy]]:
        """Per text, the files holding it in `dataset_ids` (None: all), earliest first, at most `MAX_COPIES` each."""
        if not text_ids:
            return {}
        scope = "" if dataset_ids is None else "AND f.dataset_id = ANY(:dataset_ids)"
        rows = await self.session.execute(
            text(
                f"""
                SELECT text_id, file_id, dataset_id, display_name, date FROM (
                    SELECT f.text_id, f.id AS file_id, f.dataset_id,
                           coalesce(nullif(f.metadata->>'title', ''), f.filename) AS display_name,
                           coalesce({content_date_sql()}, f.date_created) AS date,
                           row_number() OVER (PARTITION BY f.text_id ORDER BY f.date_created, f.id) AS rank
                    FROM file f WHERE f.text_id = ANY(:text_ids) {scope}
                ) c WHERE rank <= :most ORDER BY text_id, rank
                """
            ),
            {"text_ids": text_ids, "most": MAX_COPIES, "dataset_ids": sorted(dataset_ids or [])},
        )
        cards: dict[str, list[FileCopy]] = {}
        for row in rows.mappings():
            cards.setdefault(row["text_id"], []).append(FileCopy.model_validate(dict(row)))
        return cards

    async def get_email_copies(
        self, meaningful_hash: str, exclude_file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[str]:
        """Other email files with this meaningful hash (the same message), limited to `dataset_ids` (None: all)."""
        query = (
            select(FileTable.id)
            .where(
                files_where(
                    and_(
                        FileTable.metadata_.has_key("meaningful_hash"),
                        FileTable.metadata_["meaningful_hash"].astext == meaningful_hash,
                    ),
                    lookup="meaningful_hash",
                    wanted=meaningful_hash,
                ),
                FileTable.id != exclude_file_id,
            )
            .order_by(FileTable.id)
        )
        if dataset_ids is not None:
            query = query.where(FileTable.dataset_id.in_(dataset_ids))
        return list((await self.session.scalars(query)).all())

    async def get_conversation_emails(
        self, conversation_id: str, file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[ConversationEmailText]:
        """The emails sharing `conversation_id` in `dataset_ids` (None: all), each with its text.

        One per message: copies (same meaningful hash or Message-ID) are listed once, preferring `file_id`.
        """
        return await self._conversation_rows(
            condition="f.metadata ? 'conversation_id' AND f.metadata->>'conversation_id' = :conversation_id"
            if current_scope() is None
            else "f.id IN (SELECT cipher_find_files('conversation_id', :conversation_id))",
            params={"conversation_id": conversation_id, "file_id": file_id},
            dataset_ids=dataset_ids,
        )

    async def get_subject_candidates(
        self, subject_key: str, file_id: str, date_from: datetime, date_to: datetime, dataset_id: str
    ) -> list[ConversationEmailText]:
        """Emails in `dataset_id` sent between the dates whose subject contains `subject_key`, each with its text.

        A loose pre-filter: callers compare the full subject key and check the quotes.
        """
        subject = (
            "f.filetype_group = 'email' AND lower(f.metadata->>'title') LIKE :subject_pattern"
            if current_scope() is None
            else "f.id IN (SELECT cipher_find_files('subject_like', :subject_pattern))"
        )
        return await self._conversation_rows(
            condition=f"{subject} AND (f.metadata->>'date_sent')::timestamptz BETWEEN :date_from AND :date_to",
            params={
                "subject_pattern": contains_pattern(subject_key),  # LIKE so the subject trigram index serves it
                "file_id": file_id,
                "date_from": date_from,
                "date_to": date_to,
            },
            dataset_ids=frozenset({dataset_id}),
        )

    async def _conversation_rows(
        self, condition: str, params: dict, dataset_ids: frozenset[str] | None
    ) -> list[ConversationEmailText]:
        scope = "" if dataset_ids is None else "AND f.dataset_id = ANY(:dataset_ids)"
        message_key = "coalesce(f.metadata->>'meaningful_hash', f.metadata->>'message_id', f.id)"
        query = text(
            f"""
            SELECT DISTINCT ON ({message_key} COLLATE "C")
                f.id AS file_id, f.metadata->>'title' AS title,
                f.metadata->'sent_from'->>'name' AS from_name, f.metadata->'sent_from'->>'value' AS from_address,
                (f.metadata->>'date_sent')::timestamptz AS date_sent, left(t.content, :max_chars) AS content
            FROM file f JOIN extracted_text t ON t.id = f.text_id
            WHERE {condition} {scope}
            ORDER BY {message_key} COLLATE "C", f.id = :file_id DESC, f.id
            LIMIT :limit
            """
        )
        bound = {**params, "max_chars": _MAX_CONVERSATION_TEXT_CHARS, "limit": _MAX_CONVERSATION_EMAILS}
        if dataset_ids is not None:
            bound["dataset_ids"] = list(dataset_ids)
        rows = (await self.session.execute(query, bound)).mappings().all()
        emails = [
            ConversationEmailText(
                email=ConversationEmail(
                    file_id=row["file_id"],
                    title=row["title"],
                    from_name=row["from_name"],
                    from_address=row["from_address"],
                    date_sent=row["date_sent"],
                ),
                text=row["content"] or "",
            )
            for row in rows
        ]
        return sorted(
            emails, key=lambda member: (member.email.date_sent is None, member.email.date_sent or datetime.min)
        )

    async def get_file_ids_with_text(self, file_ids: list[str]) -> set[str]:
        """The subset of `file_ids` that already have a text."""
        return set(await self.get_text_ids(file_ids))

    async def get_existing_text_ids(self, text_ids: list[str]) -> set[str]:
        """The subset of `text_ids` already stored."""
        if not text_ids:
            return set()
        return set(
            (await self.session.scalars(select(ExtractedTextTable.id).where(ExtractedTextTable.id.in_(text_ids)))).all()
        )

    async def upsert(self, extracted: ExtractedTextCreate) -> ExtractedText:
        """Point a file at its text, storing the text only if no copy has stored it yet (see `upsert_many`)."""
        await self.upsert_many([extracted])
        self.session.expire_all()
        stored = await self.get_by_file_id(extracted.file_id)
        assert stored is not None
        return stored

    async def upsert_many(self, extracted: Sequence[ExtractedTextCreate]) -> None:
        """Point files at their texts in a few statements, storing each text only if no copy has stored it yet.

        The text id is the sha256 of the content, so a copy whose text is already stored costs nothing extra; a
        stored text without boxes (`layout`) takes them from a re-read of the same words.
        A file whose current text an analyst corrected (`is_content_corrected`) keeps it. Each file gets its
        own metadata (headers, document properties) and `source_tags` / `message_states`; a text no file
        holds any more is deleted, and the texts' `dataset_ids` are recomputed. Doesn't commit.
        """
        if not extracted:
            return
        file_ids = [item.file_id for item in extracted]
        files = {
            row.id: row for row in (await self.session.scalars(select(FileTable).where(FileTable.id.in_(file_ids))))
        }
        if missing := set(file_ids) - set(files):
            raise ValueError(f"files {sorted(missing)} do not exist")
        previous = {row.id: row.text_id for row in files.values() if row.text_id is not None}
        corrected = set(
            await self.session.scalars(
                select(ExtractedTextTable.id).where(
                    ExtractedTextTable.id.in_(set(previous.values())), ExtractedTextTable.is_content_corrected
                )
            )
        )

        texts: dict[str, dict[str, Any]] = {}
        copies: list[dict[str, Any]] = []
        for item in extracted:
            if previous.get(item.file_id) in corrected:
                continue
            data = strip_null_bytes(item.model_dump(mode="json"))
            metadata = data.pop("metadata")
            text_metadata, copy_metadata = split_metadata(metadata)
            data.update({column: (metadata or {}).get(key) for key, column in TEXT_COLUMNS.items()})
            data.pop("file_id")
            text_id = text_id_for(data["content"])
            texts.setdefault(
                text_id,
                {**data, "id": text_id, "metadata_": text_metadata, "dataset_ids": [files[item.file_id].dataset_id]},
            )
            copies.append(
                {
                    "id": item.file_id,
                    "text_id": text_id,
                    "metadata_": copy_metadata,
                    "source_tags": item.source_tags(),
                    "message_states": item.message_states(),
                }
            )
        if not copies:
            return
        insert = pg_insert(ExtractedTextTable).values(list(texts.values()))
        # Same words, same text: only its boxes may be new (a page re-read with a model that records them).
        await self.session.execute(
            insert.on_conflict_do_update(
                index_elements=["id"],
                set_={"layout": insert.excluded.layout},
                where=ExtractedTextTable.layout.is_(None) & insert.excluded.layout.is_not(None),
            )
        )
        await self.session.execute(update(FileTable), copies)
        replaced = sorted(
            {previous[copy["id"]] for copy in copies if previous.get(copy["id"]) not in (None, copy["text_id"])}
        )
        if replaced:
            await self._delete_unheld(replaced)
        await self._rehome_summaries([copy["id"] for copy in copies if copy["id"] not in previous])
        await content_datasets(self.session, text_ids=sorted(texts))

    async def attach(self, *, copies: list[tuple[str, str, DocumentMetadata | EmailMetadata | None]]) -> None:
        """Point files at texts already stored, each with its own metadata: `(file_id, text_id, metadata)`.

        For a copy whose bytes were already extracted (same sha256): no parser or OCR runs. Doesn't commit.
        """
        for file_id, text_id, metadata in copies:
            view = ExtractedTextCreate(file_id=file_id, content="", extractor=TextExtractor.PYPARSE, metadata=metadata)
            _, copy_metadata = split_metadata(view.model_dump(mode="json")["metadata"])
            await self.session.execute(
                update(FileTable)
                .where(FileTable.id == file_id)
                .values(
                    text_id=text_id,
                    metadata_=copy_metadata,
                    source_tags=view.source_tags(),
                    message_states=view.message_states(),
                )
            )
        await self._rehome_summaries([file_id for file_id, _, _ in copies])
        await content_datasets(self.session, text_ids=sorted({text_id for _, text_id, _ in copies}))

    async def _rehome_summaries(self, file_ids: list[str]) -> None:
        """Files that just got a text are keyed by it now: their bytes' summary moves onto the text.

        Only once no copy of those bytes is left without text; dropped instead when the text has its own summary.
        The byte-keyed row is deleted with a `Delete` statement so the search read model drops its document.
        """
        if not file_ids:
            return
        sha256s = list(
            (
                await self.session.execute(
                    text(
                        "SELECT DISTINCT f.sha256 FROM file f WHERE f.id = ANY(:ids) "
                        "AND EXISTS (SELECT 1 FROM chunk c WHERE c.sha256 = f.sha256)"
                    ),
                    {"ids": file_ids},
                )
            ).scalars()
        )
        if not sha256s:
            return
        moving = list(
            (
                await self.session.execute(
                    text(
                        "SELECT c.id FROM chunk c WHERE c.sha256 = ANY(:s) "
                        "AND NOT EXISTS (SELECT 1 FROM file f WHERE f.sha256 = c.sha256 AND f.text_id IS NULL)"
                    ),
                    {"s": sha256s},
                )
            ).scalars()
        )
        if not moving:
            return
        await self.session.execute(
            text(
                """
                INSERT INTO chunk (id, text_id, dataset_ids, filetype_groups, chunk_index, start_offset, end_offset,
                                   text, is_summary, generated_by, language, embedding, text_tsv, text_translated,
                                   translation_ids)
                SELECT encode(sha256(convert_to(t.text_id || ':-1:0', 'UTF8')), 'hex'), t.text_id, c.dataset_ids,
                       c.filetype_groups, c.chunk_index, c.start_offset, c.end_offset, c.text, true, c.generated_by,
                       c.language, c.embedding, c.text_tsv, c.text_translated, c.translation_ids
                FROM chunk c
                CROSS JOIN LATERAL (SELECT min(f.text_id) AS text_id FROM file f WHERE f.sha256 = c.sha256) t
                WHERE c.id = ANY(:ids) AND NOT EXISTS (SELECT 1 FROM chunk s WHERE s.text_id = t.text_id AND s.is_summary)
                """
            ),
            {"ids": moving},
        )
        await self.session.execute(delete(ChunkTable).where(ChunkTable.id.in_(moving)))
        rows = await self.session.execute(select(FileTable.text_id).where(FileTable.sha256.in_(sha256s)))
        text_ids = [text_id for text_id in rows.scalars() if text_id]
        await content_datasets(self.session, text_ids=text_ids, sha256s=sha256s)

    async def _delete_unheld(self, text_ids: list[str]) -> None:
        held = exists().where(FileTable.text_id == ExtractedTextTable.id)
        gone = list(
            (
                await self.session.scalars(
                    delete(ExtractedTextTable)
                    .where(ExtractedTextTable.id.in_(text_ids), ~held)
                    .returning(ExtractedTextTable.id)
                )
            ).all()
        )
        if gone:  # text spans point at their text without a foreign key
            await self.session.execute(
                text("DELETE FROM mention WHERE mentioned_type = 'EXTRACTED_TEXT' AND mentioned_id = ANY(:gone)"),
                {"gone": gone},
            )
        await content_datasets(self.session, text_ids=[text_id for text_id in text_ids if text_id not in gone])

    async def delete_by_file_id(self, file_id: str) -> bool:
        """Detach a file from its text (deleting the text when no other file holds it)."""
        text_id = await self.session.scalar(select(FileTable.text_id).where(FileTable.id == file_id))
        if text_id is None:
            return False
        await self.session.execute(
            update(FileTable).where(FileTable.id == file_id).values(text_id=None, metadata_=None)
        )
        await self._delete_unheld([text_id])
        return True
