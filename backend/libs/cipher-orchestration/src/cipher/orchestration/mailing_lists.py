"""Mailing lists -> `group` entities (docs/entities.md §4). Part of `extract-relationships`.

For every email that went through a list people post to (`EmailMetadata.mailing_list`):
- one `group` entity (kind `email_group`) per list that at least two people posted to (a
  per-message reply token or a list only one sender uses is a feed, not a group), with an
  `entity_group` detail row;
- `has_selector` group -> the list address selector, so the `emailed` edges already pointing at
  that address roll up to the group (one edge per message, not one per member);
- `member_of` person -> group for each sender who posts to it, once their address resolves to
  one person, or -- when the list relays the post under its own address ("Simon Ashby
  (Meetup)") -- once the poster's name mention resolves to a person (re-run after
  `resolve-entities` to add those).

Emails parsed before list detection existed have no `mailing_list` key: their headers are read
from the file once and the result is written back onto `extracted_text.metadata`.
Distribution lists (`link_distribution_lists`): an address named like one (`dl-…@`, the
common Exchange convention) becomes a `group` of kind `email_group` that `has_selector`
the address, named after the display name senders used for it. Its members are not in the
email; they stay unknown until something shows them.

Dataset-wide and idempotent: re-running only adds what is new.
"""

from collections import Counter, defaultdict
from email.parser import BytesHeaderParser

from loguru import logger
from pyselectors.normalize import normalize_email
from sqlalchemy import delete, func, literal, select, true, update
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from cipher.datastores.postgres.repositories.entity import add_entity_datasets
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.schemas.content.email import RELAYED_SUFFIX, MailingList
from cipher.schemas.graph.group import DISTRIBUTION_LIST_PATTERN, GroupKind, is_distribution_list_address
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipSource, RelationshipType
from cipher.utils.uri import local_path

_EMAIL_GROUP = "email"


def _headers_mailing_list(uri: str) -> MailingList | None:
    with local_path(uri).open("rb") as handle:
        message = BytesHeaderParser().parse(handle)
    return MailingList.from_headers({k.lower(): " ".join(str(v).split()) for k, v in message.items()})


async def _list_emails(session: AsyncSession, dataset_id: str) -> list[tuple[MailingList, str | None, str]]:
    """(list, sender address, file id) for every list email in the dataset, backfilling `mailing_list` on old rows.

    List headers belong to the copy (`file.metadata`), like the header mentions keyed by the file.
    """
    rows = (
        await session.execute(
            select(
                FileTable.id,
                FileTable.uri,
                FileTable.metadata_.has_key("mailing_list"),
                FileTable.metadata_["mailing_list"],
                FileTable.metadata_["sent_from"]["value"].astext,
            ).where(
                FileTable.dataset_id == dataset_id,
                FileTable.filetype_group == _EMAIL_GROUP,
                FileTable.metadata_.is_not(None),
            )
        )
    ).all()
    found: list[tuple[MailingList, str | None, str]] = []
    backfilled = 0
    for file_id, uri, has_key, stored, sender in rows:
        if has_key:
            mailing_list = MailingList.model_validate(stored) if stored else None
        else:
            try:
                mailing_list = _headers_mailing_list(uri)
            except OSError as exc:
                logger.warning(f"Can't read headers of {uri}: {exc}")
                continue
            value = mailing_list.model_dump() if mailing_list else None
            await session.execute(
                update(FileTable)
                .where(FileTable.id == file_id)
                .values(metadata_=FileTable.metadata_.op("||")(literal({"mailing_list": value}, type_=JSONB)))
            )
            backfilled += 1
        if mailing_list:
            found.append((mailing_list, sender, file_id))
    if backfilled:
        logger.info(f"Read list headers from {backfilled} emails parsed before list detection")
    return found


async def _group_ids(session: AsyncSession, dataset_id: str, lists: dict[str, MailingList]) -> dict[str, str]:
    """List key -> group entity id, creating the missing ones."""
    rows = (
        await session.execute(
            select(GroupTable.key, GroupTable.entity_id).where(
                GroupTable.kind == GroupKind.EMAIL_GROUP,
                GroupTable.key.in_(list(lists)),
            )
        )
    ).all()
    existing = {key: entity_id for key, entity_id in rows}
    await add_entity_datasets(session, entity_ids=list(existing.values()), dataset_ids=[dataset_id])
    for key, mailing_list in lists.items():
        if key in existing:
            continue
        name = mailing_list.name or mailing_list.address or key
        entity = EntityTable(
            dataset_ids=[dataset_id],
            entity_type=EntityType.GROUP,
            display_name=name,
            display_name_normalized=normalize_name(name),
            aliases=[a for a in {mailing_list.address, mailing_list.list_id} if a and a != name],
            source=EntitySource.EXTRACTION,
        )
        session.add(entity)
        await session.flush()
        session.add(
            GroupTable(
                entity_id=entity.id,
                dataset_ids=[dataset_id],
                kind=GroupKind.EMAIL_GROUP,
                key=key,
                platform=_EMAIL_GROUP,
                description=f"List-Id {mailing_list.list_id}" if mailing_list.list_id else None,
            )
        )
        existing[key] = entity.id
    return existing


async def _relayed_posters(session: AsyncSession, file_ids: list[str]) -> dict[str, str]:
    """File id -> the person a relayed sender's name mention (`header.from.relayed`) resolved to."""
    rows = (
        await session.execute(
            select(MentionTable.mentioned_id, MentionTable.entity_id)
            .join(EntityTable, EntityTable.id == MentionTable.entity_id)
            .where(
                MentionTable.mentioned_id.in_(file_ids),
                MentionTable.field_path == f"header.from{RELAYED_SUFFIX}",
                EntityTable.entity_type == EntityType.PERSON,
            )
        )
    ).all()
    return {key: value for key, value in rows}


async def _sole_person_owners(session: AsyncSession, selector_ids: set[str]) -> dict[str, str]:
    rows = (
        await session.execute(
            select(EntityRelationshipTable.dst_entity_id, EntityRelationshipTable.src_entity_id)
            .join(EntityTable, EntityTable.id == EntityRelationshipTable.src_entity_id)
            .where(
                EntityRelationshipTable.dst_entity_id.in_(list(selector_ids)),
                EntityRelationshipTable.relationship_type == RelationshipType.HAS_SELECTOR,
                EntityTable.entity_type == EntityType.PERSON,
            )
        )
    ).all()
    owners: dict[str, set[str]] = defaultdict(set)
    for selector_id, owner_id in rows:
        owners[selector_id].add(owner_id)
    return {selector_id: next(iter(o)) for selector_id, o in owners.items() if len(o) == 1}


async def _upsert_edges(session: AsyncSession, values: list[dict]) -> None:
    if not values:
        return
    insert_stmt = pg_insert(EntityRelationshipTable).values(values)
    await session.execute(
        insert_stmt.on_conflict_do_update(
            constraint="uq_entity_relationship_triple",
            set_={"attributes": insert_stmt.excluded.attributes},
        )
    )


async def _relayed_names(session: AsyncSession, file_ids: list[str]) -> dict[str, str]:
    """File id -> the normalized name of a relayed sender ("Simon Ashby (Meetup)"), resolved or not."""
    rows = await session.execute(
        select(MentionTable.mentioned_id, MentionTable.normalized_value).where(
            MentionTable.mentioned_id.in_(file_ids), MentionTable.field_path == f"header.from{RELAYED_SUFFIX}"
        )
    )
    return {file_id: name for file_id, name in rows.all() if name}


async def _prune_groups(session: AsyncSession, *, dataset_id: str, keep: set[str]) -> int:
    """Delete extracted, unverified mailing-list groups of this dataset alone that no longer qualify (edges cascade)."""
    stale = (
        (
            await session.execute(
                select(GroupTable.entity_id)
                .join(EntityTable, EntityTable.id == GroupTable.entity_id)
                .where(
                    GroupTable.dataset_ids == [dataset_id],
                    GroupTable.kind == GroupKind.EMAIL_GROUP,
                    ~GroupTable.key.regexp_match(DISTRIBUTION_LIST_PATTERN, flags="i"),
                    GroupTable.key.notin_(keep) if keep else true(),
                    EntityTable.source == EntitySource.EXTRACTION,
                    EntityTable.is_verified.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    if stale:
        await session.execute(delete(EntityTable).where(EntityTable.id.in_(stale)))
    return len(stale)


async def link_mailing_lists(
    session: AsyncSession, *, dataset_id: str, selector_index: dict[str, str], min_posters: int = 2
) -> dict[str, int]:
    """Create / update the dataset's mailing-list groups and their edges. Returns counts.

    A list becomes a group only once `min_posters` different people have posted to it (by
    address, or by name for a relayed sender); one sender or the list itself is a newsletter.
    Extracted groups that stop qualifying are removed unless someone verified them.
    """
    list_emails = [found for found in await _list_emails(session, dataset_id) if found[0].is_posting_list]
    relayed_names = await _relayed_names(session, [file_id for _, _, file_id in list_emails])
    posters: dict[str, set[str]] = defaultdict(set)
    for mailing_list, sender, file_id in list_emails:
        if name := relayed_names.get(file_id):
            posters[mailing_list.key].add(f"name:{name}")
        elif sender and normalize_email(sender) != normalize_email(mailing_list.address or ""):
            posters[mailing_list.key].add(normalize_email(sender))
    qualified = {key for key, found in posters.items() if len(found) >= min_posters}
    pruned = await _prune_groups(session, dataset_id=dataset_id, keep=qualified)
    list_emails = [found for found in list_emails if found[0].key in qualified]
    if not list_emails:
        await session.commit()
        return {"lists": 0, "pruned": pruned}
    lists = {mailing_list.key: mailing_list for mailing_list, _, _ in list_emails}
    group_ids = await _group_ids(session, dataset_id, lists)

    posts: dict[str, Counter[str]] = defaultdict(Counter)
    for mailing_list, sender, _ in list_emails:
        if sender and (selector_id := selector_index.get(normalize_email(sender))):
            posts[mailing_list.key][selector_id] += 1
    owners = await _sole_person_owners(session, {s for counter in posts.values() for s in counter})
    relayed = await _relayed_posters(session, [file_id for _, _, file_id in list_emails])

    edge = {"dataset_ids": [dataset_id], "directed": True, "source": RelationshipSource.EXTRACTION}
    address_edges = [
        {
            **edge,
            "src_entity_id": group_ids[key],
            "dst_entity_id": selector_id,
            "relationship_type": RelationshipType.HAS_SELECTOR,
            "weight": None,
            "attributes": {"via": "list_headers"},
        }
        for key, mailing_list in lists.items()
        if (selector_id := selector_index.get(normalize_email(mailing_list.address or "")))
    ]
    member_posts: Counter[tuple[str, str]] = Counter()
    for key, counter in posts.items():
        for selector_id, count in counter.items():
            if person_id := owners.get(selector_id):
                member_posts[(person_id, group_ids[key])] += count
    for mailing_list, _, file_id in list_emails:
        if person_id := relayed.get(file_id):
            member_posts[(person_id, group_ids[mailing_list.key])] += 1
    member_edges = [
        {
            **edge,
            "src_entity_id": person_id,
            "dst_entity_id": group_id,
            "relationship_type": RelationshipType.MEMBER_OF,
            "weight": None,
            "attributes": {"evidence": "posted_to_list", "posts": count},
        }
        for (person_id, group_id), count in member_posts.items()
    ]
    await _upsert_edges(session, address_edges + member_edges)
    await session.commit()
    return {
        "lists": len(lists),
        "pruned": pruned,
        "list_emails": len(list_emails),
        "addresses": len(address_edges),
        "members": len(member_edges),
    }


async def _header_name_for(session: AsyncSession, *, dataset_id: str, selector_id: str) -> str | None:
    """The display name senders most often wrote next to this address."""
    address = aliased(MentionTable)
    name = aliased(MentionTable)
    row = (
        await session.execute(
            select(name.surface_text, func.count().label("uses"))
            .join(address, (address.file_id == name.file_id) & (address.field_path == name.field_path))
            .where(
                address.dataset_ids.contains([dataset_id]),
                address.entity_id == selector_id,
                name.selector_type.is_(None),
                name.entity_attribute == "name",
            )
            .group_by(name.surface_text)
            .order_by(func.count().desc())
            .limit(1)
        )
    ).first()
    return row[0] if row else None


async def link_distribution_lists(
    session: AsyncSession, *, dataset_id: str, selector_index: dict[str, str]
) -> dict[str, int]:
    """An email group per `dl-…` address, joined to it by `has_selector`. Returns counts."""
    addresses = {
        address: selector_id for address, selector_id in selector_index.items() if is_distribution_list_address(address)
    }
    if not addresses:
        return {"distribution_lists": 0}
    rows = (
        await session.execute(
            select(GroupTable.key, GroupTable.entity_id).where(
                GroupTable.kind == GroupKind.EMAIL_GROUP,
                GroupTable.key.in_(list(addresses)),
            )
        )
    ).all()
    existing = {key: entity_id for key, entity_id in rows}
    await add_entity_datasets(session, entity_ids=list(existing.values()), dataset_ids=[dataset_id])
    created = 0
    edges = []
    for address, selector_id in addresses.items():
        group_id = existing.get(address)
        if group_id is None:
            name = await _header_name_for(session, dataset_id=dataset_id, selector_id=selector_id) or address
            entity = EntityTable(
                dataset_ids=[dataset_id],
                entity_type=EntityType.GROUP,
                display_name=name,
                display_name_normalized=normalize_name(name),
                aliases=[address] if address != name else [],
                source=EntitySource.EXTRACTION,
            )
            session.add(entity)
            await session.flush()
            session.add(
                GroupTable(
                    entity_id=entity.id,
                    dataset_ids=[dataset_id],
                    kind=GroupKind.EMAIL_GROUP,
                    key=address,
                    platform=_EMAIL_GROUP,
                    description="Named like a distribution list; members unknown",
                )
            )
            group_id = entity.id
            created += 1
        edges.append(
            {
                "dataset_ids": [dataset_id],
                "directed": True,
                "source": RelationshipSource.EXTRACTION,
                "src_entity_id": group_id,
                "dst_entity_id": selector_id,
                "relationship_type": RelationshipType.HAS_SELECTOR,
                "weight": None,
                "attributes": {"via": "distribution_list_name"},
            }
        )
    await _upsert_edges(session, edges)
    await session.commit()
    return {"distribution_lists": len(addresses), "created": created}
