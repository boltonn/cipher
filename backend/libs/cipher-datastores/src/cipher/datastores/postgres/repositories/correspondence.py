"""Who-sent-what-to-whom-when filters, matched per copy against email header mentions.

Header mentions are copy-level (`mention.file_id` = the copy, `field_path` = header.from / header.to[i] / ...),
and a copy's date lives on `file.metadata`. A text (and so its chunks) matches when **one** of its copies
satisfies every condition at once: copies are never merged, so "from Alice to Bob" doesn't match a text
held by an Alice→Carol copy and a Dan→Bob copy. See docs/proposals/shared-content.md §6.4.
"""

from datetime import UTC, datetime, time, timedelta

from cipher.schemas.content.email import EmailCountGroupBy
from cipher.schemas.content.search import CorrespondenceFilters

ROLE_PATHS = {
    "sender": r"m.field_path ~ '^header\.(from|sender)'",
    "recipient": r"m.field_path ~ '^header\.(to|cc|bcc)\['",
    "participant": "m.field_path LIKE 'header.%'",
}
PARTY_ROLE = {
    EmailCountGroupBy.SENDER: "sender",
    EmailCountGroupBy.RECIPIENT: "recipient",
    EmailCountGroupBy.CORRESPONDENT: "participant",
}


def content_date_sql(file_alias: str = "f") -> str:
    """A copy's content date: an email's `date_sent`, else a document's `date_content_created`."""
    return (
        f"cast(coalesce({file_alias}.metadata->>'date_sent', {file_alias}.metadata->>'date_content_created') "
        "AS timestamptz)"
    )


def identity_sql(key: str) -> str:
    """An entity plus the email/phone/... selectors it `has_selector`."""
    return (
        f"SELECT cast(:{key} AS text) UNION SELECT r.dst_entity_id FROM entity_relationship r "
        f"WHERE r.src_entity_id = :{key} AND r.relationship_type = 'HAS_SELECTOR'"
    )


def copy_conditions(filters: CorrespondenceFilters, params: dict, *, file_alias: str = "f") -> list[str]:
    """Conditions one copy (`file_alias`) must meet, all together; uncorrelated `IN` subqueries on `mention`."""
    conditions: list[str] = []
    for role, entity_ids in (
        ("sender", filters.sent_from),
        ("recipient", filters.sent_to),
        ("participant", filters.participants),
    ):
        keys = [f"{role}_{index}" for index in range(len(entity_ids or []))]
        params.update(zip(keys, entity_ids or [], strict=True))
        # sender / recipient: any of the ids (one person + their extra addresses);
        # participants: every id must be on the email ("between a and b").
        groups = [keys] if role != "participant" else [[key] for key in keys]
        for group in groups:
            if not group:
                continue
            identity = " UNION ".join(f"({identity_sql(key)})" for key in group)
            conditions.append(
                f"{file_alias}.id IN (SELECT m.file_id FROM mention m WHERE {ROLE_PATHS[role]} "
                f"AND m.entity_id IN ({identity}))"
            )
    if filters.date_from:
        params["date_from"] = datetime.combine(filters.date_from, time(), tzinfo=UTC)
        conditions.append(f"{content_date_sql(file_alias)} >= :date_from")
    if filters.date_to:
        params["date_before"] = datetime.combine(filters.date_to + timedelta(days=1), time(), tzinfo=UTC)
        conditions.append(f"{content_date_sql(file_alias)} < :date_before")
    return conditions


def text_correspondence_predicate(
    filters: CorrespondenceFilters, params: dict, *, text_column: str, extra_copy_conditions: list[str] | None = None
) -> str | None:
    """`text_column IN (texts with a copy meeting every condition)`, or None when nothing is filtered.

    `extra_copy_conditions` (on alias `f`: source tags, message states, the dataset scope) must hold on that
    same copy. Under a scoped session row-level security on `file` limits it to copies the reader can see.
    """
    conditions = [*copy_conditions(filters, params), *(extra_copy_conditions or [])]
    if not conditions:
        return None
    return f"{text_column} IN (SELECT f.text_id FROM file f WHERE f.text_id IS NOT NULL AND {' AND '.join(conditions)})"
