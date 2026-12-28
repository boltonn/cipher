"""The translation cache: look up, store and correct segment translations by content key."""

from datetime import UTC, datetime

from sqlalchemy import func, select, text as sa_text
from sqlalchemy.dialects.postgresql import array, insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.translation import TranslationRepository
from cipher.datastores.postgres.tables.chunk import ChunkTable
from cipher.datastores.postgres.tables.translation import TranslationTable
from cipher.schemas.content.translation import Translation, TranslationReviewItem


def _to_schema(row: TranslationTable) -> Translation:
    return Translation(
        id=row.id,
        source_language=row.source_language,
        target_language=row.target_language,
        text_translated=row.text_translated,
        text_machine=row.text_machine,
        model=row.model,
        issues=row.issues or [],
        is_corrected=row.is_corrected,
        corrected_by=row.corrected_by,
        date_created=row.date_created,
        date_corrected=row.date_corrected,
    )


class PostgresTranslationRepository(TranslationRepository):
    """Segment translations shared by every file that contains the same text."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, translation_id: str) -> Translation | None:
        """One translation by id."""
        row = await self.session.get(TranslationTable, translation_id)
        return _to_schema(row) if row else None

    async def get_many(self, translation_ids: list[str]) -> dict[str, Translation]:
        """The stored translations among `translation_ids`, by id."""
        if not translation_ids:
            return {}
        rows = await self.session.execute(select(TranslationTable).where(TranslationTable.id.in_(set(translation_ids))))
        return {row.id: _to_schema(row) for row in rows.scalars()}

    async def store(self, translations: list[Translation]) -> None:
        """Insert machine translations; a row already there (and any correction of it) is kept. Caller commits."""
        if not translations:
            return
        values = [
            translation.model_dump(include={"id", "source_language", "target_language", "text_translated", "model"})
            | {"issues": [str(issue) for issue in translation.issues]}
            for translation in translations
        ]
        await self.session.execute(
            insert(TranslationTable).values(values).on_conflict_do_nothing(index_elements=["id"])
        )

    async def record(self, sources: dict[str, str], *, dataset_id: str | None) -> None:
        """Note each translation's source text and that `dataset_id` uses it (for the review list). Caller commits."""
        if not sources:
            return
        await self.session.execute(
            sa_text(
                "UPDATE translation t SET text_source = COALESCE(t.text_source, s.text_source), "
                "dataset_ids = CASE WHEN CAST(:d AS varchar) IS NULL OR CAST(:d AS varchar) = ANY(t.dataset_ids) "
                "THEN t.dataset_ids ELSE array_append(t.dataset_ids, CAST(:d AS varchar)) END "
                "FROM unnest(CAST(:ids AS varchar[]), CAST(:texts AS text[])) AS s(id, text_source) "
                "WHERE t.id = s.id AND (t.text_source IS NULL "
                "OR (CAST(:d AS varchar) IS NOT NULL AND NOT CAST(:d AS varchar) = ANY(t.dataset_ids)))"
            ),
            {"ids": list(sources), "texts": list(sources.values()), "d": dataset_id},
        )

    async def dataset_ids(self, translation_id: str) -> list[str] | None:
        """The datasets a translation was made for; None when it doesn't exist."""
        row = await self.session.get(TranslationTable, translation_id)
        return None if row is None else list(row.dataset_ids or [])

    async def list_for_review(
        self, *, dataset_ids: list[str] | None, limit: int, offset: int
    ) -> tuple[list[TranslationReviewItem], int]:
        """Uncorrected translations with issues, in these datasets (None: all).

        The passages most chunks hold come first (one correction fixes each of them), then most issues.
        """
        conditions = [
            TranslationTable.issues != sa_text("'[]'::jsonb"),
            ~TranslationTable.is_corrected,
            TranslationTable.text_source.is_not(None),
        ]
        if dataset_ids is not None:
            conditions.append(TranslationTable.dataset_ids.overlap(dataset_ids))
        total = await self.session.scalar(select(func.count()).select_from(TranslationTable).where(*conditions))
        holding = [ChunkTable.translation_ids.contains(array([TranslationTable.id]))]
        if dataset_ids is not None:
            holding.append(ChunkTable.dataset_ids.overlap(dataset_ids))
        chunk_count = (
            select(func.count()).select_from(ChunkTable).where(*holding).correlate(TranslationTable).scalar_subquery()
        )
        rows = await self.session.execute(
            select(TranslationTable, chunk_count)
            .where(*conditions)
            .order_by(
                chunk_count.desc(),
                func.jsonb_array_length(TranslationTable.issues).desc(),
                func.length(TranslationTable.text_source).desc(),
                TranslationTable.id,
            )
            .limit(limit)
            .offset(offset)
        )
        items = [
            TranslationReviewItem(text_source=row.text_source or "", chunk_count=count, translation=_to_schema(row))
            for row, count in rows.tuples()
        ]
        return items, total or 0

    async def replace_machine(self, translation: Translation) -> None:
        """Overwrite a machine translation (a re-translation with a newer model); corrected rows are left alone."""
        row = await self.session.get(TranslationTable, translation.id)
        if row is None:
            await self.store([translation])
        elif not row.is_corrected:
            row.text_translated = translation.text_translated
            row.model = translation.model
            row.issues = [str(issue) for issue in translation.issues]
            row.source_language = translation.source_language

    async def correct(self, translation_id: str, *, text_translated: str, corrected_by: str) -> Translation | None:
        """An analyst's fix: keep the model's output in `text_machine`, clear the issues. Caller commits."""
        row = await self.session.get(TranslationTable, translation_id)
        if row is None:
            return None
        if not row.is_corrected:
            row.text_machine = row.text_translated
        row.text_translated = text_translated
        row.is_corrected = True
        row.corrected_by = corrected_by
        row.issues = []
        row.date_corrected = datetime.now(UTC)
        await self.session.flush()
        return _to_schema(row)

    async def write_chunk_english(self, chunks: list[tuple[str, str | None, list[str]]]) -> None:
        """Copy each chunk's English onto it, for keyword search: (chunk id, English or None, translation ids).

        `text_tsv` (the core keyword ranker's) is rebuilt over both texts where it is in use; under
        pg_search it stays NULL and the BM25 index reads `text_translated` itself. Caller commits.
        """
        if not chunks:
            return
        await self.session.execute(
            sa_text(
                "UPDATE chunk SET text_translated = :english, translation_ids = CAST(:ids AS varchar[]), "
                "text_tsv = CASE WHEN text_tsv IS NULL THEN NULL "
                "ELSE to_tsvector('simple', unaccent(text || ' ' || coalesce(:english, ''))) END "
                "WHERE id = :id AND text_translated IS DISTINCT FROM :english"
            ),
            [{"id": chunk_id, "english": english, "ids": ids} for chunk_id, english, ids in chunks],
        )

    async def chunks_holding(self, translation_id: str) -> list[str]:
        """Ids of the chunks whose English was built from this translation (to rewrite after a correction)."""
        rows = await self.session.execute(
            sa_text("SELECT id FROM chunk WHERE translation_ids @> ARRAY[CAST(:id AS varchar)]"), {"id": translation_id}
        )
        return [row[0] for row in rows]
