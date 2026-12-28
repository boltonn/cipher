"""Blank images: one flat colour or fully transparent (removed-image stand-ins, spacers, tracking pixels).

The files are kept and their EXIF is still read. They are tagged `blank`, which keeps models off them and
hides them from image search unless asked for. An analyst's label wins over the pixels either way.
"""

from typing import TYPE_CHECKING

from sqlalchemy import select

from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.tag import TagTable
from cipher.datastores.postgres.utils import any_of
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.interaction.tag import BLANK_TAG, TagSource, TagTargetType

if TYPE_CHECKING:
    from PIL.Image import Image as PilImage
    from sqlalchemy.ext.asyncio import AsyncSession

BLANK_SKIP = "blank image"
PIXEL_CHECK = TagSource.model("pixel-check")


def is_flat(image: "PilImage") -> bool:
    """Whether every pixel is the same colour, or fully transparent; never true of an animation or multi-page file.

    A few sampled pixels rule out almost every photo, so only a likely blank image is read in full.
    Pass the image as opened: converting a 16-bit image to RGB can flatten it.
    """
    from PIL.Image import Resampling

    if getattr(image, "n_frames", 1) > 1:
        return False
    return _is_uniform(image.resize((16, 16), Resampling.NEAREST)) and _is_uniform(image)


def _is_uniform(image: "PilImage") -> bool:
    if image.has_transparency_data:
        image = image.convert("RGBA")
        if image.getchannel("A").getextrema() == (0, 0):
            return True
    elif image.mode == "P":
        image = image.convert("RGB")
    return all(low == high for low, high in (band.getextrema() for band in image.split()))


async def blank_labels(session: "AsyncSession", *, sha256s: list[str]) -> dict[str, ModelTagType]:
    """The latest `blank` label on each of this content, where it has one."""
    rows = await session.execute(
        select(TagTable.target_id, TagTable.label)
        .where(
            TagTable.target_type == TagTargetType.CONTENT,
            TagTable.tag == BLANK_TAG,
            TagTable.label.is_not(None),
            any_of(TagTable.target_id, sha256s),
        )
        .order_by(TagTable.date_updated)
    )
    return {sha256: label for sha256, label in rows.tuples() if label is not None}


async def tag_blank_images(session: "AsyncSession", *, flat: dict[str, bool]) -> set[str]:
    """Tag flat images `blank` and return the sha256s to skip. Caller commits.

    Args:
        session: Database session.
        flat: Whether each image (by sha256) is flat, from `is_flat`.

    Returns:
        The images labelled `blank`, now or before; one labelled not `blank` is never returned.
    """
    labels = await blank_labels(session, sha256s=list(flat))
    found = {sha256 for sha256, is_blank in flat.items() if is_blank and sha256 not in labels}
    await PostgresTagRepository(session).label(
        target_type=TagTargetType.CONTENT,
        target_ids=sorted(found),
        tag=BLANK_TAG,
        label=ModelTagType.POSITIVE,
        source=PIXEL_CHECK,
    )
    return found | {sha256 for sha256, label in labels.items() if label == ModelTagType.POSITIVE}
