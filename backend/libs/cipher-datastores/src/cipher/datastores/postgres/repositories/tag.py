"""Tag repository -- the one write path for tags.

Every decision is a `tag` row (who or what, label and/or score, when). After each
write the affected targets' read copies (`tags` / `negative_tags` / `tag_scores` on image, file,
entity, event, and the location mirror of an entity) are rebuilt from those rows:
the most recent label for a tag wins, and the most recent model score per tag is kept.
"""

from datetime import UTC, datetime

from sqlalchemy import and_, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import array, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.tag import TagRepository
from cipher.datastores.postgres.repositories.enrichment import PostgresEnrichmentRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.event import EventTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.location import LocationTable
from cipher.datastores.postgres.tables.tag import TagDefinitionTable, TagTable
from cipher.datastores.postgres.tables.user import UserTable
from cipher.datastores.postgres.utils import any_of
from cipher.schemas._base.common import ModelTagType
from cipher.schemas._base.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.interaction.tag import (
    BUILT_IN_TAGS,
    TAG_STEPS,
    TagDefinition,
    TagDefinitionCreate,
    TagDefinitionUpdate,
    TagPublic,
    TagSource,
    TagSourceType,
    TagStats,
    TagStepStatus,
    TagTargetType,
)

# Per target: the latest label per tag split into positive / negative lists, and the latest score per tag.
PROJECTION_CTE = """
WITH ids AS (SELECT unnest(cast(:ids AS text[])) AS id),
labels AS (
    SELECT DISTINCT ON (target_id, tag) target_id, tag, label FROM tag
    WHERE target_type = :target_type AND target_id = ANY(cast(:ids AS text[])) AND label IS NOT NULL
    ORDER BY target_id, tag, date_updated DESC
),
scores AS (
    SELECT DISTINCT ON (target_id, tag) target_id, tag, score FROM tag
    WHERE target_type = :target_type AND target_id = ANY(cast(:ids AS text[])) AND score IS NOT NULL
    ORDER BY target_id, tag, date_updated DESC
),
proj AS (
    SELECT ids.id,
        coalesce((SELECT jsonb_agg(l.tag ORDER BY l.tag) FROM labels l
                  WHERE l.target_id = ids.id AND l.label = 'POSITIVE'), '[]'::jsonb) AS tags,
        coalesce((SELECT jsonb_agg(l.tag ORDER BY l.tag) FROM labels l
                  WHERE l.target_id = ids.id AND l.label = 'NEGATIVE'), '[]'::jsonb) AS negative_tags,
        coalesce((SELECT jsonb_object_agg(s.tag, s.score) FROM scores s
                  WHERE s.target_id = ids.id), '{}'::jsonb) AS tag_scores
    FROM ids
)
"""

PROJECTION_UPDATES: dict[TagTargetType, list[str]] = {
    TagTargetType.CONTENT: [
        "UPDATE image t SET tags = p.tags, negative_tags = p.negative_tags, tag_scores = p.tag_scores "
        "FROM proj p WHERE t.id = p.id",
        "UPDATE file t SET tags = p.tags, negative_tags = p.negative_tags, tag_scores = p.tag_scores "
        "FROM proj p WHERE t.sha256 = p.id",
    ],
    TagTargetType.ENTITY: [
        "UPDATE entity t SET tags = p.tags FROM proj p WHERE t.id = p.id",
        "UPDATE location t SET tags = p.tags FROM proj p JOIN entity e ON e.id = p.id WHERE t.id = e.location_id",
    ],
    TagTargetType.EVENT: ["UPDATE event t SET tags = p.tags FROM proj p WHERE t.id = p.id"],
}


# Per step a tag can queue: an `EXISTS` body (over `file f`) true when the step already found something there.
_ALREADY_FOUND: dict[EnrichmentType, str] = {
    EnrichmentType.IDENTITY_DOCUMENT: "SELECT 1 FROM identity_document d "
    "WHERE d.sha256 = f.sha256 AND f.dataset_id = ANY(d.dataset_ids)",
    EnrichmentType.OCR: "SELECT 1 FROM extracted_text t WHERE t.id = f.text_id AND cardinality(t.ocr_pages) > 0",
}

_INSERT_CHUNK = 4000  # rows x 7 columns per INSERT

_MIRROR_COLUMNS: dict[type, list[str]] = {
    ImageTable: ["tags", "negative_tags", "tag_scores"],
    FileTable: ["tags", "negative_tags", "tag_scores"],
    EntityTable: ["tags"],
    LocationTable: ["tags"],
    EventTable: ["tags"],
}


class PostgresTagRepository(TagRepository):
    """Records tag decisions with their source and keeps the denormalized tag columns in sync."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def label(
        self,
        *,
        target_type: TagTargetType,
        target_ids: list[str],
        tag: str,
        label: ModelTagType | None,
        source: TagSource,
        commit: bool = True,
    ) -> None:
        """Label targets positive / negative as `source`; `None` removes the tag's label from every source."""
        if not target_ids:
            return
        if label is None:
            await self._clear_labels(target_type=target_type, target_ids=target_ids, tag=tag)
        else:
            now = datetime.now(UTC)
            rows = [
                {
                    "target_type": target_type,
                    "target_id": target_id,
                    "tag": tag,
                    "label": label,
                    "source_type": source.type,
                    "source_name": source.name,
                    "date_updated": now,
                }
                for target_id in dict.fromkeys(target_ids)
            ]
            stmt = pg_insert(TagTable).values(rows)
            await self.session.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_tag",
                    set_={"label": stmt.excluded.label, "date_updated": stmt.excluded.date_updated},
                )
            )
            await self._register(target_type=target_type, names=[tag], source=source)
        await self.refresh(target_type=target_type, target_ids=target_ids)
        step = TAG_STEPS.get((target_type, tag))
        if step and label == ModelTagType.POSITIVE and source.type == TagSourceType.USER:
            await self.queue_step(step=step, sha256s=target_ids)
        if commit:
            await self.session.commit()

    async def queue_step(self, *, step: EnrichmentType, sha256s: list[str]) -> int:
        """Queue `step` for every copy of this content it found nothing on yet (an analyst's label). Caller commits."""
        found = _ALREADY_FOUND.get(step)
        rows = await self.session.execute(
            text(
                "SELECT f.id FROM file f WHERE f.sha256 = ANY(:sha256s)"
                + (f" AND NOT EXISTS ({found})" if found else "")
            ),
            {"sha256s": list(sha256s)},
        )
        file_ids = list(rows.scalars())
        return await PostgresEnrichmentRepository(session=self.session).requeue(file_ids, step, create_missing=True)

    async def step_status(
        self, *, target_type: TagTargetType, target_id: str, dataset_ids: list[str] | None = None
    ) -> list[TagStepStatus]:
        """For each tag on this content that starts a step: copies waiting for it and copies already done."""
        if target_type != TagTargetType.CONTENT:
            return []
        tags = set(await self._positive_tags(target_type=target_type, target_id=target_id))
        statuses = []
        for (kind, tag), step in TAG_STEPS.items():
            if kind != target_type or tag not in tags:
                continue
            found = _ALREADY_FOUND.get(step, "SELECT 1 WHERE false")
            row = (
                await self.session.execute(
                    text(
                        f"""SELECT count(*) FILTER (WHERE e.status = 'PENDING' AND NOT EXISTS ({found})),
                                   count(*) FILTER (WHERE EXISTS ({found}))
                            FROM file f LEFT JOIN enrichment e ON e.enrichable_type = 'FILE'
                                 AND e.enrichable_id = f.id AND e.enrichment_type = :step
                            WHERE f.sha256 = :sha256
                              AND (cast(:dataset_ids AS text[]) IS NULL OR f.dataset_id = ANY(:dataset_ids))"""
                    ),
                    {"step": step.name, "sha256": target_id, "dataset_ids": dataset_ids},
                )
            ).one()
            statuses.append(TagStepStatus(tag=tag, step=step, pending=row[0], found=row[1]))
        return statuses

    async def definitions(self, *, target_type: TagTargetType) -> list[TagDefinition]:
        """The vocabulary for a kind of target: every tag in use plus built-ins, with counts; most used first."""
        # Distinct pairs first: a hash aggregate, not count(DISTINCT) sorting every row (1.4 s -> 0.2 s at 0.5M rows)
        pairs = (
            select(TagTable.tag, TagTable.target_id).where(TagTable.target_type == target_type).distinct().subquery()
        )
        counts = dict(
            (await self.session.execute(select(pairs.c.tag, func.count()).group_by(pairs.c.tag))).tuples().all()
        )
        definitions = {
            tag.name: tag.model_copy(update={"count": counts.get(tag.name, 0)})
            for tag in BUILT_IN_TAGS
            if tag.target_type == target_type
        }
        rows = await self.session.scalars(
            select(TagDefinitionTable).where(TagDefinitionTable.target_type == target_type)
        )
        for row in rows:
            definitions.setdefault(
                row.name,
                TagDefinition(
                    name=row.name,
                    target_type=target_type,
                    description=row.description,
                    icon=row.icon,
                    count=counts.get(row.name, 0),
                ),
            )
        return sorted(definitions.values(), key=lambda tag: (-tag.count, tag.name))

    async def define(self, definition: TagDefinitionCreate, *, user_id: str) -> TagDefinition:
        """Describe a tag: a new one, or one in use that nobody described yet.

        409 (`EntityAlreadyExistsError`) when the name, ignoring case, is built in or already described.
        """
        name = definition.name.strip()
        if name.lower() in {tag.name.lower() for tag in BUILT_IN_TAGS if tag.target_type == definition.target_type}:
            raise EntityAlreadyExistsError("tag", "name", name)
        row = await self._definition_row(target_type=definition.target_type, name=name)
        if row is not None and row.description:
            raise EntityAlreadyExistsError("tag", "name", name)
        if row is None:
            row = TagDefinitionTable(target_type=definition.target_type, name=name)
            self.session.add(row)
        row.description = definition.description.strip()
        row.icon = definition.icon
        row.created_by = row.created_by or user_id
        described = TagDefinition(
            name=row.name, target_type=definition.target_type, description=row.description, icon=row.icon
        )
        await self.session.commit()
        count = await self.session.scalar(
            select(func.count(func.distinct(TagTable.target_id))).where(
                TagTable.target_type == definition.target_type, TagTable.tag == described.name
            )
        )
        return described.model_copy(update={"count": count or 0})

    async def update_definition(self, change: TagDefinitionUpdate) -> None:
        """Set a tag's icon; 404 (`EntityNotFoundError`) for built-in tags (their icons live in code) or unknown names."""
        is_built_in = any(
            tag.target_type == change.target_type and tag.name.lower() == change.name.strip().lower()
            for tag in BUILT_IN_TAGS
        )
        row = await self._definition_row(target_type=change.target_type, name=change.name.strip())
        if row is None or is_built_in:
            raise EntityNotFoundError("tag definition", change.name)
        row.icon = change.icon
        await self.session.commit()

    async def _definition_row(self, *, target_type: TagTargetType, name: str) -> TagDefinitionTable | None:
        return await self.session.scalar(
            select(TagDefinitionTable).where(
                TagDefinitionTable.target_type == target_type,
                func.lower(TagDefinitionTable.name) == name.lower(),
            )
        )

    async def _register(self, *, target_type: TagTargetType, names: list[str], source: TagSource | None = None) -> None:
        """Give every applied tag a vocabulary row (nothing when it has one, ignoring case); a person is its creator."""
        created_by = source.name if source and source.type == TagSourceType.USER else None
        rows = [{"target_type": target_type, "name": name, "created_by": created_by} for name in dict.fromkeys(names)]
        if rows:
            await self.session.execute(pg_insert(TagDefinitionTable).values(rows).on_conflict_do_nothing())

    async def score(self, *, target_type: TagTargetType, tag: str, scores: dict[str, float], model: str) -> None:
        """Record a model's confidence that `tag` applies, keyed by target id."""
        if not scores:
            return
        now = datetime.now(UTC)
        stmt = pg_insert(TagTable).values(
            [
                {
                    "target_type": target_type,
                    "target_id": target_id,
                    "tag": tag,
                    "score": score,
                    "source_type": TagSourceType.MODEL,
                    "source_name": model,
                    "date_updated": now,
                }
                for target_id, score in scores.items()
            ]
        )
        await self.session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_tag",
                set_={"score": stmt.excluded.score, "date_updated": stmt.excluded.date_updated},
            )
        )
        await self._register(target_type=target_type, names=[tag])
        await self.refresh(target_type=target_type, target_ids=list(scores))
        await self.session.commit()

    async def replace_scores(
        self,
        *,
        target_type: TagTargetType,
        target_ids: list[str],
        scores: dict[str, dict[str, float]],
        model: str,
        replaces: str,
    ) -> None:
        """Swap a model family's scores on these targets for a new version's, in one write + one refresh.

        Rows from any `source_name` starting with `replaces` (e.g. `setfitcv-heads:`) for these targets and
        tags are dropped first, so a target the new version scores below its floor loses the stale score.
        `scores` is `{tag: {target_id: score}}`.
        """
        if not target_ids:
            return
        await self.session.execute(
            delete(TagTable).where(
                TagTable.target_type == target_type,
                TagTable.target_id.in_(target_ids),
                TagTable.tag.in_(list(scores)),
                TagTable.source_type == TagSourceType.MODEL,
                TagTable.source_name.startswith(replaces),
            )
        )
        now = datetime.now(UTC)
        rows = [
            {
                "target_type": target_type,
                "target_id": target_id,
                "tag": tag,
                "score": score,
                "source_type": TagSourceType.MODEL,
                "source_name": model,
                "date_updated": now,
            }
            for tag, by_target in scores.items()
            for target_id, score in by_target.items()
        ]
        for start in range(0, len(rows), _INSERT_CHUNK):  # stays under Postgres' bind-parameter limit
            await self.session.execute(pg_insert(TagTable).values(rows[start : start + _INSERT_CHUNK]))
        await self._register(target_type=target_type, names=[tag for tag, by_target in scores.items() if by_target])
        await self.refresh(target_type=target_type, target_ids=target_ids)
        await self.session.commit()

    async def set_tags(
        self,
        *,
        target_type: TagTargetType,
        target_id: str,
        tags: list[str],
        source: TagSource,
    ) -> None:
        """Make a target's positive tags exactly `tags` (a free-form tag list edit), recording only the changes."""
        current = set(await self._positive_tags(target_type=target_type, target_id=target_id))
        wanted = {tag.strip() for tag in tags if tag.strip()}
        for tag in sorted(wanted - current):
            await self.label(
                target_type=target_type,
                target_ids=[target_id],
                tag=tag,
                label=ModelTagType.POSITIVE,
                source=source,
            )
        for tag in sorted(current - wanted):
            await self.label(
                target_type=target_type,
                target_ids=[target_id],
                tag=tag,
                label=None,
                source=source,
            )

    async def list_for_target(self, *, target_type: TagTargetType, target_id: str) -> list[TagPublic]:
        """Every source's decision on a target, newest first, with users' display names."""
        result = await self.session.execute(
            select(TagTable, UserTable.name)
            .outerjoin(
                UserTable,
                and_(
                    TagTable.source_type == TagSourceType.USER,
                    UserTable.id == TagTable.source_name,
                ),
            )
            .where(TagTable.target_type == target_type, TagTable.target_id == target_id)
            .order_by(TagTable.date_updated.desc(), TagTable.id)
        )
        return [
            TagPublic.model_validate({**row.__dict__, "source_display_name": user_name or row.source_name})
            for row, user_name in result.all()
        ]

    async def label_authors(
        self, *, target_type: TagTargetType, target_ids: list[str], tag: str, exclude_user_id: str
    ) -> list[str]:
        """Names of the other users holding a label for `tag` on these targets -- what a clear would remove."""
        result = await self.session.execute(
            select(UserTable.name)
            .join(TagTable, UserTable.id == TagTable.source_name)
            .where(
                TagTable.target_type == target_type,
                TagTable.target_id.in_(target_ids),
                TagTable.tag == tag,
                TagTable.label.is_not(None),
                TagTable.source_type == TagSourceType.USER,
                TagTable.source_name != exclude_user_id,
            )
            .group_by(UserTable.name)
            .order_by(UserTable.name.collate("C"))
        )
        return list(result.scalars().all())

    async def names(self, *, target_type: TagTargetType, query: str | None = None, limit: int = 50) -> list[str]:
        """Tag names in use on this kind of target, most used first, optionally containing `query`."""
        stmt = select(TagTable.tag).where(TagTable.target_type == target_type)
        if query:
            stmt = stmt.where(TagTable.tag.icontains(query, autoescape=True))
        result = await self.session.execute(
            stmt.group_by(TagTable.tag).order_by(func.count().desc(), TagTable.tag.collate("C")).limit(limit)
        )
        return list(result.scalars().all())

    async def stats(self, *, user_id: str, limit: int = 200) -> list[TagStats]:
        """Per tag and target kind: analyst positives / negatives, model coverage, `user_id`'s labels; busiest first."""
        user = TagTable.source_type == TagSourceType.USER
        targets = func.count(TagTable.target_id.distinct())
        rows = await self.session.execute(
            select(
                TagTable.tag,
                TagTable.target_type,
                targets.filter(user, TagTable.label == ModelTagType.POSITIVE).label("labelled"),
                targets.filter(user, TagTable.label == ModelTagType.NEGATIVE).label("rejected"),
                targets.filter(TagTable.source_type == TagSourceType.MODEL).label("predicted"),
                func.count().filter(user, TagTable.source_name == user_id).label("by_you"),
                func.max(TagTable.date_updated).label("date_last_used"),
            )
            .group_by(TagTable.tag, TagTable.target_type)
            .order_by(func.count().desc(), TagTable.tag.collate("C"), TagTable.target_type.collate("C"))
            .limit(limit)
        )
        return [TagStats.model_validate(row, from_attributes=True) for row in rows]

    async def file_tags(self, file_ids: list[str]) -> dict[str, list[str]]:
        """Current positive tags of these files (their content's), for decorating search results."""
        if not file_ids:
            return {}
        rows = await self.session.execute(
            select(FileTable.id, FileTable.tags).where(FileTable.id.in_(list(dict.fromkeys(file_ids))))
        )
        return dict(rows.tuples().all())

    async def tagged_content(self, tags: list[str]) -> list[str]:
        """sha256s of content carrying any of these positive tags (GIN-indexed on `image.tags` / `file.tags`)."""
        rows = await self.session.execute(
            select(FileTable.sha256).where(FileTable.tags.has_any(array(tags))).distinct()
        )
        return list(rows.scalars().all())

    async def retarget(self, *, target_type: TagTargetType, source_id: str, target_id: str) -> None:
        """Move one target's tags onto another (an entity merge); the target's own decisions win on conflict.

        Doesn't commit -- it runs inside the caller's merge transaction.
        """
        await self.session.execute(
            text(
                "UPDATE tag a SET target_id = :target_id WHERE target_type = :target_type "
                "AND target_id = :source_id AND NOT EXISTS (SELECT 1 FROM tag b "
                "WHERE b.target_type = a.target_type AND b.target_id = :target_id AND b.tag = a.tag "
                "AND b.source_type = a.source_type AND b.source_name = a.source_name)"
            ),
            {"target_type": target_type.name, "source_id": source_id, "target_id": target_id},
        )
        await self.delete_for_targets(target_type=target_type, target_ids=[source_id])
        await self.refresh(target_type=target_type, target_ids=[target_id])

    async def forget_model(self, *, target_type: TagTargetType, target_ids: list[str], tag: str) -> None:
        """Drop every model's score and label for `tag` on these targets (people's labels stay). Caller commits."""
        if not target_ids:
            return
        await self.session.execute(
            delete(TagTable).where(
                TagTable.target_type == target_type,
                TagTable.target_id.in_(target_ids),
                TagTable.tag == tag,
                TagTable.source_type == TagSourceType.MODEL,
            )
        )
        await self.refresh(target_type=target_type, target_ids=target_ids)

    async def delete_for_targets(self, *, target_type: TagTargetType, target_ids: list[str]) -> None:
        """Purge the tags of deleted targets (no FK -- `target_id` is polymorphic). Caller commits."""
        await self.session.execute(
            delete(TagTable).where(TagTable.target_type == target_type, any_of(TagTable.target_id, target_ids))
        )

    async def refresh(self, *, target_type: TagTargetType, target_ids: list[str]) -> None:
        """Rebuild the denormalized tag columns of these targets from their `tag` rows. Caller commits."""
        params = {"ids": list(dict.fromkeys(target_ids)), "target_type": target_type.name}
        for statement in PROJECTION_UPDATES[target_type]:
            await self.session.execute(text(PROJECTION_CTE + statement), params)
        # Raw UPDATEs bypass the ORM: expire the tag columns of rows already loaded in this session
        # so the next read sees the new tags (only those columns -- callers may still hold the rows).
        for row in list(self.session.identity_map.values()):
            columns = _MIRROR_COLUMNS.get(type(row))
            if columns:
                self.session.expire(row, columns)

    async def _clear_labels(self, *, target_type: TagTargetType, target_ids: list[str], tag: str) -> None:
        scope = (
            TagTable.target_type == target_type,
            TagTable.target_id.in_(target_ids),
            TagTable.tag == tag,
        )
        await self.session.execute(update(TagTable).where(*scope).values(label=None))
        await self.session.execute(delete(TagTable).where(*scope, TagTable.score.is_(None)))

    async def _positive_tags(self, *, target_type: TagTargetType, target_id: str) -> list[str]:
        rows = await self.session.execute(
            text(PROJECTION_CTE + "SELECT tags FROM proj"),
            {"ids": [target_id], "target_type": target_type.name},
        )
        return rows.scalar_one()
