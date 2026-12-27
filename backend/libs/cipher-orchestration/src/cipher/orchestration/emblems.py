"""Emblems: find logos, crests and seals among a dataset's images, read their wordmarks and propose owners.

`emblem_candidates` scores every embedded image with a zero-shot CLIP prompt set (kept as the image's
`tag_scores["emblem"]`) plus three rules: shortest side, aspect and more than two colours. An analyst's
`emblem` label overrides both ways. In `find_emblems` the local vision model then finds the marks in each
candidate with their boxes, words and the organization they name: a logo file becomes one `emblem` row (the
whole image), a page, screenshot or photo one row per mark (a crop with its own hash and CLIP embedding). A
candidate with none is stored rejected (automatically, undoable).

`match_emblems` proposes owners (organizations and club groups) for unassigned emblems, never assigning
except where an analyst already decided: an emblem whose perceptual hash is within a few bits of one
reference emblem's owner is assigned to it, one that close to an emblem an analyst rejected is rejected.
Otherwise a proposal (`emblem_match`) for review: by name (an owner's whole name read in the emblem) or by
appearance (CLIP similarity to an owner's reference emblems).
"""

import base64
import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse

import numpy as np
from loguru import logger
from sqlalchemy import select, text
from tqdm import tqdm

from cipher.datastores.postgres.repositories.emblem import OWNER_SQL, PostgresEmblemRepository, hamming
from cipher.datastores.postgres.repositories.enrichment import in_scope
from cipher.datastores.postgres.repositories.image import PostgresImageRepository
from cipher.datastores.postgres.tables.file import FileTable
from cipher.names.normalize import fold, split_tokens
from cipher.orchestration.org_structure import INSTITUTION_WORDS
from cipher.schemas.identity.emblem import (
    EMBLEM_DETECTOR,
    EMBLEM_TAG,
    WHOLE_IMAGE,
    EmblemAssignmentMethod,
    EmblemCreate,
    EmblemMatchCreate,
    EmblemMatchMethod,
)
from cipher.schemas.ingestion.enrichment import EnrichmentType

if TYPE_CHECKING:
    from PIL.Image import Image
    from pyprompt import PromptRunner
    from pyprompt.schemas import LlmEmblem
    from setfitcv.model import CLIP
    from sqlalchemy import Row
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.orchestration.clip_tags import ClipTagFilter

MAX_NAME_TOKENS = 6
MIN_NAME_SCORE = 0.7
"""A name covering under 40% of the wordmark (`0.5 + 0.5 * share`) is too weak to propose."""


def perceptual_hash(image: "Image") -> str:
    """64-bit difference hash (dHash) as 16 hex digits: the same logo resized or re-encoded stays within a few bits."""
    from PIL import Image, ImageOps

    small = (ImageOps.exif_transpose(image) or image).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = np.asarray(small, dtype=np.int16)
    bits = (pixels[:, 1:] > pixels[:, :-1]).flatten()
    return f"{int(''.join('1' if bit else '0' for bit in bits), 2):016x}"


def has_colours(image: "Image", *, minimum: int = 3) -> bool:
    """More than two colours: not a bar, a rule or two-tone text fragment."""
    colours = image.convert("RGB").getcolors(maxcolors=1 << 16)
    return colours is None or len(colours) >= minimum


def name_windows(value: str, *, max_tokens: int = MAX_NAME_TOKENS, min_length: int = 4) -> set[str]:
    """Every run of up to `max_tokens` folded words in `value`, as the `folded` name key would spell it."""
    words = split_tokens(fold(" ".join(value.split())))[:80]
    windows = set()
    for start in range(len(words)):
        for end in range(start + 1, min(start + max_tokens, len(words)) + 1):
            window = " ".join(words[start:end])
            if len(window) >= min_length:
                windows.add(window)
    return windows


async def _labels(session: "AsyncSession", *, image_ids: list[str]) -> dict[str, bool]:
    """Analysts' `emblem` labels: `{image id: is an emblem}`."""
    rows = await session.execute(
        text(
            """SELECT target_id, label FROM tag WHERE target_type = 'CONTENT' AND tag = :tag
               AND source_type = 'USER' AND target_id = ANY(:ids)"""
        ),
        {"tag": EMBLEM_TAG, "ids": image_ids},
    )
    return {target_id: label == "POSITIVE" for target_id, label in rows.tuples()}


async def _file_paths(session: "AsyncSession", *, dataset_id: str, image_ids: list[str]) -> dict[str, Path]:
    rows = await session.execute(
        text(
            """SELECT DISTINCT ON (sha256) sha256, uri FROM file
               WHERE dataset_id = :dataset_id AND sha256 = ANY(:ids) ORDER BY sha256, id"""
        ),
        {"dataset_id": dataset_id, "ids": image_ids},
    )
    return {sha256: Path(unquote(urlparse(uri).path)) for sha256, uri in rows.tuples()}


def data_url(image: "Image") -> str:
    """The image as a PNG `data:` URL for the model."""
    out = BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def merge_marks(marks: list["LlmEmblem"], *, gap: int = 20) -> list["LlmEmblem"]:
    """Join boxes that are one mark: overlapping, or touching and naming the same organization (a symbol + wordmark)."""

    def joined(a: "LlmEmblem", b: "LlmEmblem") -> bool:
        (ay0, ax0, ay1, ax1), (by0, bx0, by1, bx1) = a.box_2d, b.box_2d
        overlap = min(ay1, by1) - max(ay0, by0) > 0 and min(ax1, bx1) - max(ax0, bx0) > 0
        near = min(ay1, by1) - max(ay0, by0) > -gap and min(ax1, bx1) - max(ax0, bx0) > -gap
        same_owner = bool(a.organization) and fold(a.organization) == fold(b.organization)
        return overlap or (near and same_owner)

    merged: list[LlmEmblem] = []
    for mark in marks:
        for index, kept in enumerate(merged):
            if joined(kept, mark):
                (ky0, kx0, ky1, kx1), (my0, mx0, my1, mx1) = kept.box_2d, mark.box_2d
                merged[index] = kept.model_copy(
                    update={
                        "box_2d": [min(ky0, my0), min(kx0, mx0), max(ky1, my1), max(kx1, mx1)],
                        "text": " ".join(part for part in (kept.text, mark.text) if part).strip(),
                        "organization": kept.organization or mark.organization,
                    }
                )
                break
        else:
            merged.append(mark)
    return merged


def mark_box(mark: "LlmEmblem", *, whole_share: float = 0.7) -> dict:
    """The mark's normalized box; the whole image when it covers most of it (a logo file)."""
    y0, x0, y1, x1 = (min(max(value, 0), 1000) / 1000 for value in mark.box_2d)
    if (y1 - y0) * (x1 - x0) >= whole_share:
        return WHOLE_IMAGE
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def crop(image: "Image", box: dict) -> "Image":
    """The box's pixels (the whole image for `WHOLE_IMAGE`)."""
    if box == WHOLE_IMAGE:
        return image
    width, height = image.size
    return image.crop(
        (
            int(box["x"] * width),
            int(box["y"] * height),
            int((box["x"] + box["width"]) * width),
            int((box["y"] + box["height"]) * height),
        )
    )


def _emblem_row(
    row,
    *,
    embedding: list[float],
    box: dict,
    part: "Image",
    mark: "LlmEmblem | None",
    clip: "CLIP",
    clip_model: str,
    detector: str,
    confidence: float,
) -> EmblemCreate:
    """An emblem in `row`'s image: the whole image reuses its embedding, a crop gets its own."""
    model_name = row.embedding_model
    if box != WHOLE_IMAGE:
        embedding = list(clip.embed_imgs_batch(clip.preprocess_imgs([part.convert("RGB")]))[0])
        model_name = clip_model
    return EmblemCreate(
        image_id=row.id,
        dataset_ids=list(row.dataset_ids),
        bounding_box=box,
        detector_model=detector,
        detection_confidence=confidence,
        perceptual_hash=perceptual_hash(part),
        wordmark=(mark.text.strip() or None) if mark else None,
        suggested_owner=(mark.organization.strip() or None) if mark else None,
        embedding=embedding,
        embedding_model=model_name,
    )


async def emblem_candidates(
    session: "AsyncSession",
    *,
    dataset_id: str,
    clip_filter: "ClipTagFilter",
    min_side: int = 32,
    max_aspect: float = 6.0,
) -> list["Row"]:
    """Score the dataset's embedded images; returns the likely emblems among them that weren't checked before."""
    rows = (
        await session.execute(
            text(
                """SELECT id, width, height, dataset_ids, embedding_model FROM image
                   WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND embedding IS NOT NULL"""
            ),
            {"dataset_id": dataset_id},
        )
    ).all()
    in_files = select(FileTable.sha256).where(
        FileTable.dataset_id == dataset_id, in_scope(EnrichmentType.EMBLEM_DETECTION)
    )
    read = set(await session.scalars(in_files.distinct()))
    rows = [row for row in rows if row.id in read]
    labels = await _labels(session, image_ids=[row.id for row in rows])
    images = PostgresImageRepository(session=session)
    scores: dict[str, float] = {}
    for batch in itertools.batched(rows, 1_000):  # all of them at once wouldn't fit in memory
        embeddings = await images.get_embeddings([row.id for row in batch])
        scores |= {image_id: clip_filter.score(embedding) for image_id, embedding in embeddings.items()}
    await images.set_tag_scores(tag=EMBLEM_TAG, scores=scores, model=clip_filter.model_name)
    await session.commit()

    def is_candidate(row) -> bool:
        if row.id in labels:
            return labels[row.id]
        short, long = sorted((row.width or 0, row.height or 0))
        return scores[row.id] >= clip_filter.threshold and short >= min_side and long <= max_aspect * short

    checked = await PostgresEmblemRepository(session=session).checked_image_ids(dataset_id=dataset_id)
    candidates = [row for row in rows if is_candidate(row) and row.id not in checked]
    logger.info(f"Emblem candidates: {len(candidates):,} new ones among {len(rows):,} images")
    return candidates


async def find_emblems(
    session: "AsyncSession",
    *,
    dataset_id: str,
    candidates: Sequence["Row"],
    clip_filter: "ClipTagFilter",
    clip: "CLIP",
    reader: "PromptRunner | None" = None,
    min_side: int = 32,
    fine_detail_side: int = 600,
) -> Counter[str]:
    """Find the emblems in the `emblem_candidates` and read them. Returns counts.

    With a `reader` (the local vision model) each candidate is checked: every mark it finds becomes an emblem
    with its box (the whole image for a logo file, a crop of a page, screenshot or photo otherwise), the words
    in it and the organization it names. An image with none is stored rejected (automatic, so an analyst can
    undo it) and never asked about again. Images longer than `fine_detail_side` get the model's largest image
    budget, so small marks on a page are seen.
    """
    from PIL import Image, UnidentifiedImageError

    from cipher.utils.images import open_upright

    counts: Counter[str] = Counter(candidates=len(candidates))
    images = PostgresImageRepository(session=session)
    emblems = PostgresEmblemRepository(session=session)
    labels = await _labels(session, image_ids=[row.id for row in candidates])
    paths = await _file_paths(session, dataset_id=dataset_id, image_ids=[row.id for row in candidates])
    for row in tqdm(candidates, desc="Emblems", unit=" image"):
        path = paths.get(row.id)
        if path is None:
            counts["no_file"] += 1
            continue
        is_labelled = bool(labels.get(row.id))
        embedding = (await images.get_embeddings([row.id]))[row.id]

        def emblem_row(
            box: dict, part: "Image.Image", mark: "LlmEmblem | None", *, row=row, embedding=embedding
        ) -> EmblemCreate:
            return _emblem_row(
                row,
                embedding=embedding,
                box=box,
                part=part,
                mark=mark,
                clip=clip,
                clip_model=clip_filter.model_name,
                detector="analyst" if labels.get(row.id) else (reader.model_name if reader else EMBLEM_DETECTOR),
                confidence=clip_filter.score(embedding),
            )

        try:
            image = open_upright(path.read_bytes())  # boxes in the upright frame, as every image step
            if not is_labelled and not has_colours(image):
                counts["two_colours"] += 1
                continue
            if reader is None:
                found = [emblem_row(WHOLE_IMAGE, image, None)]
            else:
                reading = await reader.find_emblems(data_url(image), fine_detail=max(image.size) > fine_detail_side)
                found = []
                for mark in merge_marks(reading.emblems):
                    box = mark_box(mark)
                    part = crop(image, box)
                    if min(part.size) < min_side:
                        counts["too_small"] += 1
                        continue
                    found.append(emblem_row(box, part, mark))
                found = list({json.dumps(e.bounding_box, sort_keys=True): e for e in found}.values())
                if not found:
                    found = [emblem_row(WHOLE_IMAGE, image, None)]
                    is_rejected = not is_labelled
                else:
                    is_rejected = False
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
            logger.warning(f"Emblem candidate {row.id[:12]} not read: {error}")
            counts["unreadable"] += 1
            continue
        await emblems.upsert(found)
        if reader is not None and is_rejected:
            await emblems.reject(await emblems.ids_for_images([row.id]), method=EmblemAssignmentMethod.AUTOMATIC)
            counts["not_emblem"] += 1
        else:
            counts["emblems"] += len(found)
            counts["cropped"] += sum(e.bounding_box != WHOLE_IMAGE for e in found)
        await session.commit()
    counts["boxes_embedded"] = await embed_drawn_boxes(
        session, dataset_id=dataset_id, clip=clip, model_name=clip_filter.model_name
    )
    logger.success(
        f"Emblems: {counts['emblems']:,} new ({counts['cropped']:,} cropped from pages and photos) in "
        f"{len(candidates):,} new candidates; {counts['not_emblem']:,} with none"
    )
    return counts


async def embed_drawn_boxes(session: "AsyncSession", *, dataset_id: str, clip: "CLIP", model_name: str) -> int:
    """Embed the crops of emblems an analyst drew or redrew (their embedding is cleared). Returns how many."""
    from cipher.utils.images import open_upright

    rows = (
        await session.execute(
            text(
                """SELECT em.id, em.bounding_box,
                       (SELECT f.uri FROM file f WHERE f.sha256 = em.image_id ORDER BY f.parent_id IS NOT NULL, f.id
                        LIMIT 1) AS uri
                   FROM emblem em WHERE em.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND em.embedding IS NULL"""
            ),
            {"dataset_id": dataset_id},
        )
    ).all()
    embedded = 0
    for row in tqdm(rows, desc="Embedding drawn emblem boxes", disable=not rows):
        if row.uri is None:
            continue
        try:
            part = crop(open_upright(Path(unquote(urlparse(row.uri).path)).read_bytes()), row.bounding_box)
        except OSError as error:
            logger.warning(f"Emblem {row.id}: image unreadable ({error})")
            continue
        vector = list(clip.embed_imgs_batch(clip.preprocess_imgs([part.convert("RGB")]))[0])
        await session.execute(
            text("UPDATE emblem SET embedding = CAST(:vector AS vector), embedding_model = :model WHERE id = :id"),
            {"id": row.id, "vector": str(vector), "model": model_name},
        )
        embedded += 1
    await session.commit()
    return embedded


async def match_emblems(
    session: "AsyncSession",
    *,
    dataset_id: str,
    min_similarity: float = 0.9,
    max_hash_distance: int = 4,
    reject_similarity: float = 0.95,
) -> Counter[str]:
    """Propose owners for the dataset's unassigned emblems (see the module docstring). Returns counts."""
    counts: Counter[str] = Counter()
    unassigned = (
        await session.execute(
            text(
                """SELECT id, embedding::text AS vector, perceptual_hash, wordmark, suggested_owner FROM emblem
                   WHERE dataset_ids @> ARRAY[CAST(:d AS text)] AND entity_id IS NULL AND date_rejected IS NULL"""
            ),
            {"d": dataset_id},
        )
    ).all()
    references = (
        await session.execute(
            text(
                """SELECT id, entity_id, embedding::text AS vector, perceptual_hash FROM emblem
                   WHERE is_representative AND entity_id IS NOT NULL"""
            )
        )
    ).all()
    rejected = (
        await session.execute(
            text(
                """SELECT embedding::text AS vector, perceptual_hash FROM emblem
                   WHERE date_rejected IS NOT NULL AND rejection_method = 'MANUAL'"""
            )
        )
    ).all()
    counts["unassigned"] = len(unassigned)
    vector = _vectors
    reference_vectors, rejected_vectors = vector([r.vector for r in references]), vector([r.vector for r in rejected])
    by_owner: dict[str, list[int]] = defaultdict(list)
    for index, reference in enumerate(references):
        by_owner[reference.entity_id].append(index)

    emblems = PostgresEmblemRepository(session=session)
    proposals: list[EmblemMatchCreate] = []
    for emblem in tqdm(unassigned, desc="Emblem owners", unit=" emblem"):
        own = vector([emblem.vector])
        if _is_like(
            emblem.perceptual_hash,
            own,
            [r.perceptual_hash for r in rejected],
            rejected_vectors,
            max_hash_distance=max_hash_distance,
            min_similarity=reject_similarity,
        ):
            await emblems.reject([emblem.id], method=EmblemAssignmentMethod.AUTOMATIC)
            counts["rejected"] += 1
            continue
        hash_owners = {
            references[i].entity_id
            for i in range(len(references))
            if emblem.perceptual_hash
            and references[i].perceptual_hash
            and hamming(emblem.perceptual_hash, references[i].perceptual_hash) <= max_hash_distance
        }
        if len(hash_owners) == 1:
            await emblems.assign(
                [emblem.id], entity_id=hash_owners.pop(), method=EmblemAssignmentMethod.AUTOMATIC, confidence=1.0
            )
            counts["assigned"] += 1
            continue
        if len(own) and len(reference_vectors):
            similarities = reference_vectors @ own[0]
            for owner, indexes in by_owner.items():
                best = float(similarities[indexes].max())
                if best >= min_similarity:
                    proposals.append(
                        EmblemMatchCreate(
                            emblem_id=emblem.id,
                            entity_id=owner,
                            similarity_score=best,
                            match_method=EmblemMatchMethod.APPEARANCE,
                        )
                    )
        proposals += await _name_proposals(session, emblem=emblem, dataset_id=dataset_id)
    counts["withdrawn"] = await emblems.withdraw_pending(
        [emblem.id for emblem in unassigned], keep={(p.emblem_id, p.entity_id) for p in proposals}
    )
    counts["proposed"] = await emblems.add_matches(proposals)
    await session.commit()
    logger.success(
        f"Emblem owners: {counts['assigned']:,} assigned by look-alike, {counts['proposed']:,} proposals, "
        f"{counts['rejected']:,} rejected as look-alikes of rejected ones ({counts['unassigned']:,} unassigned)"
    )
    return counts


def name_score(key: str, *, wordmark: list[str], suggested: str) -> float:
    """How surely an owner whose name key is `key` is the one an emblem names.

    0.9 for the owner the model recognized; the share of the wordmark the name covers when written in it
    whole (a lone word inside longer text, "Soccer" in "Rowan Soccer", doesn't count); 0.8 for the read
    name plus an institution word ("Rowan" -> Rowan University); 0.75 for a slightly longer name with the
    read words in order ("Rowan Soccer" -> Rowan Mens Soccer).
    """
    words = key.split(" ")
    if key == suggested:
        return 0.9
    for start in range(len(wordmark) - len(words) + 1):
        if wordmark[start : start + len(words)] == words:
            if len(words) == 1 and start > 0:
                return 0.0
            return min(1.0, 0.5 + 0.5 * len(key) / max(len(" ".join(wordmark)), 1))
    for read in {tuple(suggested.split(" ")) if suggested else (), tuple(wordmark[:MAX_NAME_TOKENS])}:
        if not read or words[0] != read[0]:
            continue
        if tuple(words[:-1]) == read and words[-1] in INSTITUTION_WORDS:
            return 0.8
        remaining = iter(words)
        if len(read) > 1 and len(words) <= len(read) + 2 and all(word in remaining for word in read):
            return 0.75
    return 0.0


async def _name_proposals(session: "AsyncSession", *, emblem, dataset_id: str) -> list[EmblemMatchCreate]:
    """Owners named by the emblem, scored by `name_score`.

    Its name (or an alias) written in it, the owner the model recognized, or a name the read one starts.
    """
    wordmark = split_tokens(fold(" ".join((emblem.wordmark or "").split())))[:80]
    suggested = " ".join(split_tokens(fold(" ".join((emblem.suggested_owner or "").split()))))
    windows = name_windows(emblem.wordmark or "") | ({suggested} if suggested else set())
    if not windows:
        return []
    starts = sorted({f"{read.split(' ')[0]} %" for read in (suggested, " ".join(wordmark)) if len(read) >= 4})
    rows = await session.execute(
        text(
            f"""SELECT k.entity_id, k.key FROM entity_name_key k JOIN entity e ON e.id = k.entity_id
                WHERE k.key_type IN ('folded', 'translit') AND (k.key = ANY(:windows) OR k.key LIKE ANY(:starts))
                  AND {OWNER_SQL} AND e.dataset_ids @> ARRAY[CAST(:d AS text)]
                LIMIT 500"""
        ),
        {"windows": sorted(windows), "starts": starts, "d": dataset_id},
    )
    scores: dict[str, float] = {}
    for entity_id, key in rows.tuples():
        scores[entity_id] = max(name_score(key, wordmark=wordmark, suggested=suggested), scores.get(entity_id, 0.0))
    # a much surer name ("Rowan University" written in it) outranks longer names that merely contain it
    floor = max(MIN_NAME_SCORE, max(scores.values(), default=0.0) - 0.1)
    return [
        EmblemMatchCreate(
            emblem_id=emblem.id, entity_id=entity_id, similarity_score=score, match_method=EmblemMatchMethod.NAME
        )
        for entity_id, score in scores.items()
        if score >= floor
    ]


def _vectors(values: list[str | None]) -> np.ndarray:
    """Unit-length rows (missing embeddings dropped)."""
    rows = [np.fromstring(value.strip("[]"), sep=",") for value in values if value]
    if not rows:
        return np.zeros((0, 0))
    matrix = np.asarray(rows, dtype=np.float64)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def _is_like(
    phash: str | None,
    own: np.ndarray,
    hashes: list[str | None],
    vectors: np.ndarray,
    *,
    max_hash_distance: int,
    min_similarity: float,
) -> bool:
    if phash and any(other and hamming(phash, other) <= max_hash_distance for other in hashes):
        return True
    return bool(len(own) and len(vectors) and float((vectors @ own[0]).max()) >= min_similarity)
