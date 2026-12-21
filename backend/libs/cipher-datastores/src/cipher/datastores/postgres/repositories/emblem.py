"""Emblems (logos, crests, seals) and their proposed owners. Owners are organizations and club groups."""

import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.utils import affected_rows
from cipher.schemas.identity.emblem import (
    Emblem,
    EmblemAssignmentMethod,
    EmblemCluster,
    EmblemCreate,
    EmblemMatch,
    EmblemMatchCreate,
    EmblemMatchMethod,
    EmblemMatchSearchRequest,
    EmblemMatchStatus,
    EmblemSearchRequest,
    EmblemStatus,
    EmblemSuggestion,
)

OWNER_SQL = (
    "(e.entity_type = 'ORGANIZATION' OR (e.entity_type = 'GROUP' AND EXISTS "
    "(SELECT 1 FROM entity_group g WHERE g.entity_id = e.id AND g.kind = 'CLUB')))"
)
"""An entity that can own an emblem (`e` is the entity)."""

_EMBLEM_COLUMNS = """
    em.id, em.image_id, em.bounding_box, em.detector_model, em.detection_confidence, em.perceptual_hash,
    em.wordmark, em.suggested_owner, em.dataset_ids, em.entity_id, e.display_name AS entity_name, em.assignment_method,
    em.assignment_confidence, em.is_representative, em.is_primary, em.date_rejected, em.rejection_method,
    em.date_created,
    (SELECT f.id FROM file f WHERE f.sha256 = em.image_id ORDER BY f.parent_id IS NOT NULL, f.id LIMIT 1) AS file_id,
    (SELECT count(DISTINCT coalesce(f.parent_id, f.id)) FROM file f WHERE f.sha256 = em.image_id) AS document_count,
    (SELECT count(*) FROM emblem_match m WHERE m.emblem_id = em.id AND m.status = 'PENDING') AS pending_match_count
"""
_STATUS_SQL = {
    EmblemStatus.ASSIGNED: "em.entity_id IS NOT NULL",
    EmblemStatus.UNASSIGNED: "em.entity_id IS NULL AND em.date_rejected IS NULL",
    EmblemStatus.REJECTED: "em.date_rejected IS NOT NULL",
}


def _method(name: str | None) -> EmblemAssignmentMethod | None:
    return EmblemAssignmentMethod[name] if name else None


def _emblem(row: Any) -> Emblem:
    values = dict(row._mapping)
    values["assignment_method"] = _method(values["assignment_method"])
    values["rejection_method"] = _method(values["rejection_method"])
    return Emblem.model_validate(values)


def look_alike_groups(
    emblems: list[Emblem], vectors: list[str | None], *, min_similarity: float, max_hash_distance: int
) -> list[list[int]]:
    """Indexes of emblems that look alike (CLIP cosine or perceptual hash), joined transitively."""
    parent = list(range(len(emblems)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    parsed = [np.fromstring(vector.strip("[]"), sep=",") if vector else None for vector in vectors]
    with_vectors = [i for i, vector in enumerate(parsed) if vector is not None]
    if with_vectors:
        matrix = np.asarray([parsed[i] for i in with_vectors], dtype=np.float64)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        for a, b in np.argwhere(np.triu(matrix @ matrix.T, k=1) >= min_similarity):
            parent[find(with_vectors[a])] = find(with_vectors[b])
    hashed = [(i, e.perceptual_hash) for i, e in enumerate(emblems) if e.perceptual_hash]
    for n, (i, first) in enumerate(hashed):
        for j, second in hashed[n + 1 :]:
            if hamming(first, second) <= max_hash_distance:
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(emblems)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def hamming(first: str, second: str) -> int:
    """Bits that differ between two 64-bit hex hashes."""
    return (int(first, 16) ^ int(second, 16)).bit_count()


class PostgresEmblemRepository:
    """Reads and decisions on `emblem` and `emblem_match`."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, emblems: list[EmblemCreate]) -> int:
        """Add emblems, or refresh detection fields of existing ones (assignments and rejections are kept)."""
        for emblem in emblems:
            await self.session.execute(
                text(
                    """INSERT INTO emblem (id, image_id, dataset_ids, bounding_box, detector_model,
                           detection_confidence, perceptual_hash, wordmark, suggested_owner, embedding, embedding_model, date_created)
                       VALUES (gen_random_uuid()::text, :image_id, :dataset_ids, CAST(:box AS jsonb), :detector,
                           :confidence, :phash, :wordmark, :suggested_owner, CAST(:embedding AS vector), :embedding_model, now())
                       ON CONFLICT (image_id, md5(bounding_box::text)) DO UPDATE SET
                           dataset_ids = ARRAY(SELECT DISTINCT unnest(emblem.dataset_ids || excluded.dataset_ids)),
                           detection_confidence = excluded.detection_confidence,
                           perceptual_hash = excluded.perceptual_hash,
                           wordmark = coalesce(excluded.wordmark, emblem.wordmark),
                           suggested_owner = coalesce(excluded.suggested_owner, emblem.suggested_owner),
                           embedding = excluded.embedding, embedding_model = excluded.embedding_model"""
                ),
                {
                    "image_id": emblem.image_id,
                    "dataset_ids": emblem.dataset_ids,
                    "box": json.dumps(emblem.bounding_box, sort_keys=True),
                    "detector": emblem.detector_model,
                    "confidence": emblem.detection_confidence,
                    "phash": emblem.perceptual_hash,
                    "wordmark": emblem.wordmark,
                    "suggested_owner": emblem.suggested_owner,
                    "embedding": str(emblem.embedding) if emblem.embedding is not None else None,
                    "embedding_model": emblem.embedding_model,
                },
            )
        return len(emblems)

    async def checked_image_ids(self, *, dataset_id: str) -> set[str]:
        """Images in the dataset already checked: kept as emblems or rejected (by a model or an analyst)."""
        rows = await self.session.execute(
            text("SELECT image_id FROM emblem WHERE dataset_ids @> ARRAY[CAST(:d AS text)]"), {"d": dataset_id}
        )
        return set(rows.scalars())

    async def ids_for_images(self, image_ids: list[str]) -> list[str]:
        """Whole-image emblem ids of these images."""
        rows = await self.session.execute(
            text("SELECT id FROM emblem WHERE image_id = ANY(:ids) ORDER BY image_id"), {"ids": image_ids}
        )
        return list(rows.scalars())

    async def search(self, request: EmblemSearchRequest) -> tuple[list[Emblem], int]:
        """A page of emblems, most-seen first."""
        where, params = self._filters(datasets=request.datasets, status=request.status, entity_id=request.entity_id)
        total = (await self.session.execute(text(f"SELECT count(*) FROM emblem em WHERE {where}"), params)).scalar()
        rows = await self.session.execute(
            text(
                f"""SELECT {_EMBLEM_COLUMNS} FROM emblem em LEFT JOIN entity e ON e.id = em.entity_id
                    WHERE {where} ORDER BY em.is_primary DESC, document_count DESC, em.id
                    LIMIT :limit OFFSET :offset"""
            ),
            {**params, "limit": request.limit, "offset": request.offset},
        )
        return [_emblem(row) for row in rows], int(total or 0)

    async def get(self, emblem_ids: list[str]) -> list[Emblem]:
        """These emblems (those the reader can see)."""
        rows = await self.session.execute(
            text(
                f"SELECT {_EMBLEM_COLUMNS} FROM emblem em LEFT JOIN entity e ON e.id = em.entity_id WHERE em.id = ANY(:ids)"
            ),
            {"ids": emblem_ids},
        )
        return [_emblem(row) for row in rows]

    async def clusters(
        self,
        *,
        datasets: list[str] | None,
        min_similarity: float = 0.9,
        max_hash_distance: int = 6,
        max_emblems: int = 5000,
    ) -> list[EmblemCluster]:
        """Unassigned emblems with no owner proposed, grouped into marks that look alike, most-seen first.

        Emblems with a pending proposal are Suggestions; look-alike is by embedding or perceptual hash.
        """
        where, params = self._filters(datasets=datasets, status=EmblemStatus.UNASSIGNED, entity_id=None)
        where += " AND NOT EXISTS (SELECT 1 FROM emblem_match m WHERE m.emblem_id = em.id AND m.status = 'PENDING')"
        rows = (
            await self.session.execute(
                text(
                    f"""SELECT {_EMBLEM_COLUMNS}, em.embedding::text AS vector FROM emblem em
                        LEFT JOIN entity e ON e.id = em.entity_id WHERE {where}
                        ORDER BY document_count DESC, em.id LIMIT :cap"""
                ),
                {**params, "cap": max_emblems},
            )
        ).all()
        emblems = [_emblem(row) for row in rows]
        groups = look_alike_groups(
            emblems, [row.vector for row in rows], min_similarity=min_similarity, max_hash_distance=max_hash_distance
        )
        clusters = [
            EmblemCluster(
                emblems=[emblems[i] for i in members],
                document_count=sum(emblems[i].document_count for i in members),
            )
            for members in groups
        ]
        return sorted(clusters, key=lambda cluster: (-cluster.document_count, cluster.emblems[0].id))

    async def suggestions(
        self,
        *,
        datasets: list[str] | None,
        entity_id: str | None = None,
        min_similarity: float = 0.9,
        max_hash_distance: int = 6,
    ) -> list[EmblemSuggestion]:
        """Pending owner proposals, one per look-alike group and owner, best first.

        Args:
            datasets: Only emblems found in these datasets.
            entity_id: Only proposals for this owner (its dossier's suggested emblems).
            min_similarity: Embedding similarity that makes two emblems look alike.
            max_hash_distance: Perceptual-hash distance that makes two emblems look alike.
        """
        conditions = ["m.status = 'PENDING'"]
        params: dict[str, Any] = {}
        if entity_id:
            conditions.append("m.entity_id = :entity_id")
            params["entity_id"] = entity_id
        if datasets:
            conditions.append("em.dataset_ids && CAST(:datasets AS text[])")
            params["datasets"] = datasets
        rows = (
            await self.session.execute(
                text(
                    f"""SELECT m.id AS match_id, m.emblem_id, m.entity_id, o.display_name AS owner_name,
                            o.entity_type AS owner_type, m.similarity_score, m.match_method,
                            em.embedding::text AS vector
                        FROM emblem_match m JOIN emblem em ON em.id = m.emblem_id
                        JOIN entity o ON o.id = m.entity_id
                        WHERE {" AND ".join(conditions)}"""
                ),
                params,
            )
        ).all()
        vectors = {row.emblem_id: row.vector for row in rows}
        emblems = await self.get(list(vectors))
        groups = look_alike_groups(
            emblems,
            [vectors[emblem.id] for emblem in emblems],
            min_similarity=min_similarity,
            max_hash_distance=max_hash_distance,
        )
        group_of = {emblems[i].id: n for n, members in enumerate(groups) for i in members}
        by_id = {emblem.id: emblem for emblem in emblems}
        proposals: dict[tuple[int, str], list[Any]] = {}
        for row in rows:
            proposals.setdefault((group_of[row.emblem_id], row.entity_id), []).append(row)
        owners = await self.owner_emblem_ids([entity_id for _, entity_id in proposals])
        suggestions = []
        for (_, entity_id), members in proposals.items():
            best = max(members, key=lambda row: row.similarity_score)
            group = [by_id[row.emblem_id] for row in members]
            suggestions.append(
                EmblemSuggestion(
                    entity_id=entity_id,
                    entity_name=best.owner_name,
                    entity_type=best.owner_type.lower(),
                    match_method=EmblemMatchMethod[best.match_method],
                    similarity_score=best.similarity_score,
                    match_ids=[row.match_id for row in members],
                    emblems=sorted(group, key=lambda emblem: -emblem.document_count),
                    document_count=sum(emblem.document_count for emblem in group),
                    owner_emblem_id=owners.get(entity_id),
                )
            )
        return sorted(suggestions, key=lambda item: (-item.similarity_score, -item.document_count, item.entity_id))

    async def owner_emblem_ids(self, entity_ids: list[str]) -> dict[str, str]:
        """`{owner id: emblem id}`: each owner's avatar, else its most-seen emblem."""
        rows = await self.session.execute(
            text(
                """SELECT DISTINCT ON (entity_id) entity_id, id FROM emblem WHERE entity_id = ANY(:ids)
                   ORDER BY entity_id, is_primary DESC, is_representative DESC, id"""
            ),
            {"ids": entity_ids},
        )
        return {entity_id: emblem_id for entity_id, emblem_id in rows.tuples()}

    async def file_uri(self, emblem: Emblem) -> str | None:
        """Where the emblem's image is stored."""
        row = await self.session.execute(text("SELECT uri FROM file WHERE id = :id"), {"id": emblem.file_id})
        return row.scalar()

    async def is_owner(self, entity_id: str) -> bool:
        """Whether the entity is an organization or a club group."""
        row = await self.session.execute(
            text(f"SELECT 1 FROM entity e WHERE e.id = :id AND {OWNER_SQL}"), {"id": entity_id}
        )
        return row.first() is not None

    async def assign(
        self,
        emblem_ids: list[str],
        *,
        entity_id: str,
        method: EmblemAssignmentMethod = EmblemAssignmentMethod.MANUAL,
        confidence: float | None = None,
        user_id: str | None = None,
    ) -> int:
        """Assign emblems to an owner; their pending proposals are settled (this owner confirmed, others rejected).

        An analyst's assignment also makes them reference emblems for matching.
        """
        is_manual = method == EmblemAssignmentMethod.MANUAL
        updated = affected_rows(
            await self.session.execute(
                text(
                    """UPDATE emblem SET entity_id = CAST(:entity_id AS varchar), assignment_method = :method,
                           assignment_confidence = :confidence, is_representative = :manual,
                           is_primary = is_primary AND entity_id = CAST(:entity_id AS varchar),
                           date_rejected = NULL, rejection_method = NULL, rejection_confidence = NULL
                       WHERE id = ANY(:ids)"""
                ),
                {
                    "entity_id": entity_id,
                    "method": method.name,
                    "confidence": confidence,
                    "manual": is_manual,
                    "ids": emblem_ids,
                },
            )
        )
        await self._settle_matches(emblem_ids, confirmed_entity_id=entity_id, user_id=user_id)
        await self._ensure_primary(entity_id)
        return updated

    async def unassign(self, emblem_ids: list[str]) -> int:
        """Take emblems off their owners (back to unidentified)."""
        owners = await self._owners(emblem_ids)
        updated = affected_rows(
            await self.session.execute(
                text(
                    """UPDATE emblem SET entity_id = NULL, assignment_method = NULL, assignment_confidence = NULL,
                           is_representative = false, is_primary = false WHERE id = ANY(:ids)"""
                ),
                {"ids": emblem_ids},
            )
        )
        for owner in owners:
            await self._ensure_primary(owner)
        return updated

    async def reject(
        self,
        emblem_ids: list[str],
        *,
        method: EmblemAssignmentMethod = EmblemAssignmentMethod.MANUAL,
        confidence: float | None = None,
        user_id: str | None = None,
    ) -> int:
        """Not an emblem of interest: unassigned, and its pending proposals rejected."""
        owners = await self._owners(emblem_ids)
        updated = affected_rows(
            await self.session.execute(
                text(
                    """UPDATE emblem SET entity_id = NULL, assignment_method = NULL, assignment_confidence = NULL,
                           is_representative = false, is_primary = false, date_rejected = now(),
                           rejection_method = :method, rejection_confidence = :confidence WHERE id = ANY(:ids)"""
                ),
                {"ids": emblem_ids, "method": method.name, "confidence": confidence},
            )
        )
        await self._settle_matches(emblem_ids, confirmed_entity_id=None, user_id=user_id)
        for owner in owners:
            await self._ensure_primary(owner)
        return updated

    async def unreject(self, emblem_ids: list[str]) -> int:
        """Undo "not an emblem"."""
        return affected_rows(
            await self.session.execute(
                text(
                    """UPDATE emblem SET date_rejected = NULL, rejection_method = NULL, rejection_confidence = NULL
                       WHERE id = ANY(:ids)"""
                ),
                {"ids": emblem_ids},
            )
        )

    async def set_primary(self, emblem_id: str) -> bool:
        """Make an assigned emblem its owner's avatar."""
        owner = (
            await self.session.execute(text("SELECT entity_id FROM emblem WHERE id = :id"), {"id": emblem_id})
        ).scalar()
        if owner is None:
            return False
        await self.session.execute(
            text("UPDATE emblem SET is_primary = false WHERE entity_id = :owner AND is_primary"), {"owner": owner}
        )
        await self.session.execute(
            text("UPDATE emblem SET is_representative = true, is_primary = true WHERE id = :id"), {"id": emblem_id}
        )
        return True

    async def primary_emblem_ids(self, entity_ids: list[str]) -> dict[str, str]:
        """`{owner id: emblem id}` of each owner's avatar emblem."""
        rows = await self.session.execute(
            text("SELECT entity_id, id FROM emblem WHERE is_primary AND entity_id = ANY(:ids)"), {"ids": entity_ids}
        )
        return {entity_id: emblem_id for entity_id, emblem_id in rows.tuples()}

    async def withdraw_pending(self, emblem_ids: list[str], *, keep: set[tuple[str, str]]) -> int:
        """Delete these emblems' unreviewed proposals except the (emblem, owner) pairs in `keep`: a re-run's own."""
        rows = (
            await self.session.execute(
                text(
                    "SELECT id, emblem_id, entity_id FROM emblem_match WHERE status = 'PENDING' AND emblem_id = ANY(:ids)"
                ),
                {"ids": emblem_ids},
            )
        ).all()
        stale = [row.id for row in rows if (row.emblem_id, row.entity_id) not in keep]
        if stale:
            await self.session.execute(text("DELETE FROM emblem_match WHERE id = ANY(:ids)"), {"ids": stale})
        return len(stale)

    async def add_matches(self, matches: list[EmblemMatchCreate]) -> int:
        """Propose owners; a pair already proposed (or reviewed) is left as it is."""
        added = 0
        for match in matches:
            added += affected_rows(
                await self.session.execute(
                    text(
                        """INSERT INTO emblem_match (id, emblem_id, entity_id, similarity_score, match_method,
                               status, date_created)
                           VALUES (gen_random_uuid()::text, :emblem_id, :entity_id, :score, :method, 'PENDING', now())
                           ON CONFLICT (emblem_id, entity_id) DO NOTHING"""
                    ),
                    {
                        "emblem_id": match.emblem_id,
                        "entity_id": match.entity_id,
                        "score": match.similarity_score,
                        "method": match.match_method.name,
                    },
                )
            )
        return added

    async def search_matches(self, request: EmblemMatchSearchRequest) -> tuple[list[EmblemMatch], int]:
        """A page of proposals, best first, each with its emblem."""
        conditions = ["m.status = :status"]
        params: dict[str, Any] = {"status": request.status.name}
        if request.datasets:
            conditions.append("em.dataset_ids && CAST(:datasets AS text[])")
            params["datasets"] = request.datasets
        if request.entity_id:
            conditions.append("m.entity_id = :entity_id")
            params["entity_id"] = request.entity_id
        where = " AND ".join(conditions)
        base = f"FROM emblem_match m JOIN emblem em ON em.id = m.emblem_id WHERE {where}"
        total = (await self.session.execute(text(f"SELECT count(*) {base}"), params)).scalar()
        rows = (
            await self.session.execute(
                text(
                    f"""SELECT m.id, m.emblem_id, m.entity_id, o.display_name AS entity_name, m.similarity_score,
                            m.match_method, m.status, m.date_created
                        FROM emblem_match m JOIN emblem em ON em.id = m.emblem_id
                        LEFT JOIN entity o ON o.id = m.entity_id
                        WHERE {where} ORDER BY m.similarity_score DESC, m.id LIMIT :limit OFFSET :offset"""
                ),
                {**params, "limit": request.limit, "offset": request.offset},
            )
        ).all()
        emblems = {emblem.id: emblem for emblem in await self.get([row.emblem_id for row in rows])}
        matches = [
            EmblemMatch(
                id=row.id,
                emblem_id=row.emblem_id,
                entity_id=row.entity_id,
                entity_name=row.entity_name,
                similarity_score=row.similarity_score,
                match_method=EmblemMatchMethod[row.match_method],
                status=EmblemMatchStatus[row.status],
                emblem=emblems.get(row.emblem_id),
                date_created=row.date_created,
            )
            for row in rows
        ]
        return matches, int(total or 0)

    async def review(self, match_ids: list[str], *, is_accepted: bool, user_id: str) -> int:
        """Accept (assign the emblem to that owner) or reject proposals."""
        rows = (
            await self.session.execute(
                text("SELECT id, emblem_id, entity_id FROM emblem_match WHERE id = ANY(:ids) AND status = 'PENDING'"),
                {"ids": match_ids},
            )
        ).all()
        if not is_accepted:
            await self._mark(match_ids=[row.id for row in rows], status=EmblemMatchStatus.REJECTED, user_id=user_id)
            return len(rows)
        for row in rows:
            await self.assign([row.emblem_id], entity_id=row.entity_id, user_id=user_id)
        return len(rows)

    async def repoint(self, *, source_id: str, target_id: str) -> int:
        """Move a merged owner's emblems and proposals onto the survivor (moved emblems lose the avatar flag)."""
        await self.session.execute(
            text(
                """DELETE FROM emblem_match m WHERE m.entity_id = :source AND EXISTS
                   (SELECT 1 FROM emblem_match t WHERE t.emblem_id = m.emblem_id AND t.entity_id = :target)"""
            ),
            {"source": source_id, "target": target_id},
        )
        await self.session.execute(
            text("UPDATE emblem_match SET entity_id = :target WHERE entity_id = :source"),
            {"source": source_id, "target": target_id},
        )
        moved = affected_rows(
            await self.session.execute(
                text("UPDATE emblem SET entity_id = :target, is_primary = false WHERE entity_id = :source"),
                {"source": source_id, "target": target_id},
            )
        )
        await self._ensure_primary(target_id)
        return moved

    def _filters(
        self, *, datasets: list[str] | None, status: EmblemStatus | None, entity_id: str | None
    ) -> tuple[str, dict[str, Any]]:
        conditions, params = ["true"], {}
        if datasets:
            conditions.append("em.dataset_ids && CAST(:datasets AS text[])")
            params["datasets"] = datasets
        if status:
            conditions.append(_STATUS_SQL[status])
        if entity_id:
            conditions.append("em.entity_id = :entity_id")
            params["entity_id"] = entity_id
        return " AND ".join(conditions), params

    async def _owners(self, emblem_ids: list[str]) -> list[str]:
        rows = await self.session.execute(
            text("SELECT DISTINCT entity_id FROM emblem WHERE id = ANY(:ids) AND entity_id IS NOT NULL"),
            {"ids": emblem_ids},
        )
        return list(rows.scalars())

    async def _ensure_primary(self, entity_id: str) -> None:
        """Give an owner with reference emblems and no avatar one: its most-seen reference emblem."""
        await self.session.execute(
            text(
                """UPDATE emblem SET is_primary = true WHERE id = (
                       SELECT em.id FROM emblem em WHERE em.entity_id = :owner AND em.is_representative
                       ORDER BY (SELECT count(*) FROM file f WHERE f.sha256 = em.image_id) DESC, em.id LIMIT 1)
                   AND NOT EXISTS (SELECT 1 FROM emblem p WHERE p.entity_id = :owner AND p.is_primary)"""
            ),
            {"owner": entity_id},
        )

    async def _settle_matches(
        self, emblem_ids: list[str], *, confirmed_entity_id: str | None, user_id: str | None
    ) -> None:
        rows = (
            await self.session.execute(
                text("SELECT id, entity_id FROM emblem_match WHERE emblem_id = ANY(:ids) AND status = 'PENDING'"),
                {"ids": emblem_ids},
            )
        ).all()
        await self._mark(
            match_ids=[row.id for row in rows if row.entity_id == confirmed_entity_id],
            status=EmblemMatchStatus.CONFIRMED,
            user_id=user_id,
        )
        await self._mark(
            match_ids=[row.id for row in rows if row.entity_id != confirmed_entity_id],
            status=EmblemMatchStatus.REJECTED,
            user_id=user_id,
        )

    async def _mark(self, *, match_ids: list[str], status: EmblemMatchStatus, user_id: str | None) -> None:
        if match_ids:
            await self.session.execute(
                text(
                    """UPDATE emblem_match SET status = :status, reviewed_by = :user_id, reviewed_at = :now
                       WHERE id = ANY(:ids)"""
                ),
                {"status": status.name, "user_id": user_id, "now": datetime.now(UTC), "ids": match_ids},
            )
