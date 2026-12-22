"""A name group read too long is cut down in every mention (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.mention import MANUAL_EXTRACTOR


async def test_rename_names_cuts_each_mention_to_its_own_spelling_of_the_name():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"rename-names-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        await session.flush()
        group = "wexley greg hilltop boys"

        def mention(surface: str, *, mentioned_type: str, start: int | None = None, extractor: str) -> str:
            mention_id = str(uuid4())
            session.add(
                MentionTable(
                    id=mention_id,
                    dataset_ids=[dataset_id],
                    mentioned_type=mentioned_type,
                    mentioned_id=str(uuid4()),
                    surface_text=surface,
                    normalized_value=group,
                    entity_attribute="name",
                    start_offset=start,
                    end_offset=None if start is None else start + len(surface),
                    extractor=extractor,
                )
            )
            return mention_id

        header = mention("Wexley Greg - Hilltop Boys", mentioned_type="STRUCTURED_FIELD", extractor="email_headers")
        in_text = mention("WEXLEY GREG - HILLTOP BOYS", mentioned_type="EXTRACTED_TEXT", start=40, extractor="nerd")
        await session.flush()

        repo = PostgresMentionRepository(session=session)
        assert await repo.rename_names(dataset_id=dataset_id, normalized_value=group, name="Wexley Greg") == (2, 0)

        rows = {
            r.id: r
            for r in (await session.execute(select(MentionTable).where(MentionTable.id.in_([header, in_text]))))
            .scalars()
            .all()
        }
        assert (rows[header].surface_text, rows[header].normalized_value) == ("Wexley Greg", "wexley greg")
        assert rows[header].extractor == "email_headers" and rows[header].start_offset is None
        assert (rows[in_text].surface_text, rows[in_text].start_offset, rows[in_text].end_offset) == (
            "WEXLEY GREG",
            40,
            51,
        )
        assert rows[in_text].extractor == MANUAL_EXTRACTOR
