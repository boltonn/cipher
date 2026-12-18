"""One-time backfill of `file.is_attachment` (migration 0108) for emails extracted before it existed.

Re-parses only emails that have child files, storing nothing, and marks each child that is one of the
email's true attachments (matched by sha256, then filename, each child used once -- the rule the email
viewer used). Images the body shows inline stay unmarked. Safe to re-run.

    uv run --no-sync python scripts/backfill_is_attachment.py [--dataset-id ID]
"""

import argparse
import asyncio
from collections import defaultdict

from loguru import logger
from pyparse.parsers.email import parse_email
from sqlalchemy import select, update
from tqdm import tqdm

from cipher.api.deps.connections import get_session
from cipher.datastores.postgres.tables.file import FileTable
from cipher.schemas.ingestion.file import FileBase
from cipher.utils.uri import read_bytes


def attachment_child_ids(*, attachments: list[FileBase], children: list[FileTable]) -> set[str]:
    """The children that are the email's attachments: same bytes and name first, then same bytes."""
    unmatched = list(children)
    matched: set[str] = set()
    for attachment in attachments:
        same_bytes = [child for child in unmatched if child.sha256 == attachment.sha256]
        exact = [child for child in same_bytes if child.filename == attachment.filename]
        if pick := (exact or same_bytes):
            unmatched.remove(pick[0])
            matched.add(pick[0].id)
    return matched


async def backfill(*, dataset_id: str | None) -> None:
    """Mark every email's attachment children, unmark the rest."""
    async with get_session() as session:
        parent = FileTable.__table__.alias("parent")
        query = (
            select(FileTable).join(parent, parent.c.id == FileTable.parent_id).where(parent.c.filetype_group == "email")
        )
        if dataset_id:
            query = query.where(parent.c.dataset_id == dataset_id)
        children_by_email: dict[str, list[FileTable]] = defaultdict(list)
        for child in (await session.scalars(query)).all():
            children_by_email[child.parent_id or ""].append(child)
        emails = {
            email.id: email
            for email in (await session.scalars(select(FileTable).where(FileTable.id.in_(children_by_email)))).all()
        }

        marked = failed = 0
        for email_id, children in tqdm(children_by_email.items(), desc="emails", unit="email"):
            email = emails[email_id]
            try:
                parsed = parse_email(read_bytes(email.uri), filetype=email.filetype)
            except Exception as exc:  # noqa: BLE001 -- one unreadable email must not stop the backfill
                logger.warning(f"Skipped email {email_id}: {exc}")
                failed += 1
                continue
            attachment_ids = attachment_child_ids(attachments=parsed.attachments, children=children)
            for child in children:
                is_attachment = child.id in attachment_ids
                if child.is_attachment != is_attachment:
                    await session.execute(
                        update(FileTable).where(FileTable.id == child.id).values(is_attachment=is_attachment)
                    )
            marked += len(attachment_ids)
            await session.commit()
        logger.info(f"{len(children_by_email)} emails, {marked} attachments marked, {failed} emails unreadable")


def main() -> None:
    """Run the backfill."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset-id", default=None, help="Only this dataset's emails")
    args = parser.parse_args()
    asyncio.run(backfill(dataset_id=args.dataset_id))


if __name__ == "__main__":
    main()
