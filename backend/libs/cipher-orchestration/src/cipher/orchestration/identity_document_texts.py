"""Which texts read like an identity document, kept with each text so none is read twice."""

import itertools
from html import unescape
from typing import TYPE_CHECKING

from pyiddoc import find, looks_like_document
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_TEXTS_PER_CHECK = 500


async def check_texts(session: "AsyncSession", *, dataset_id: str) -> None:
    """Record which texts of a dataset's images and PDFs hold an MRZ or read like a document; each is read once."""
    rows = await session.execute(
        text(
            """SELECT DISTINCT t.id FROM file f JOIN extracted_text t ON t.id = f.text_id
               WHERE f.dataset_id = :dataset_id AND (f.filetype_group = 'image' OR f.filetype = 'pdf')
                 AND t.is_identity_document_candidate IS NULL"""
        ),
        {"dataset_id": dataset_id},
    )
    for batch in itertools.batched(rows.scalars().all(), _TEXTS_PER_CHECK):
        text_ids = list(batch)
        contents = await session.execute(
            text("SELECT id, content FROM extracted_text WHERE id = ANY(:ids)"), {"ids": text_ids}
        )
        likely = [
            text_id
            for text_id, content in ((text_id, unescape(content or "")) for text_id, content in contents)
            if find(content) or looks_like_document(content)
        ]
        await session.execute(
            text("UPDATE extracted_text SET is_identity_document_candidate = id = ANY(:likely) WHERE id = ANY(:ids)"),
            {"ids": text_ids, "likely": likely},
        )
        await session.commit()
