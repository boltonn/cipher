"""Blank images: which pixels count, whose label wins, and what search hides.

The database tests use the dev Postgres from `.env`, rolled back.
"""

import asyncio
from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
import pytest_asyncio
from PIL import Image
from sqlalchemy import text

from cipher.datastores.postgres.repositories.image import PostgresImageRepository
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.orchestration.blank_images import is_flat, tag_blank_images
from cipher.orchestration.embed_images import _store_blank_images
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.image import BaseImageSearchParameters
from cipher.schemas.interaction.tag import BLANK_TAG, TagSource, TagTargetType


def _with_dot(image: Image.Image, value) -> Image.Image:
    image.putpixel((2, 2), value)
    return image


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        (Image.new("RGB", (9, 9), "white"), True),
        (Image.new("L", (9, 9), 255), True),
        (Image.new("P", (9, 9), 3), True),
        (Image.new("RGB", (1, 1), "black"), True),
        (_with_dot(Image.new("RGBA", (9, 9), (0, 0, 0, 0)), (200, 10, 10, 0)), True),
        (_with_dot(Image.new("RGB", (9, 9), "white"), (254, 255, 255)), False),
        (_with_dot(Image.new("RGBA", (9, 9), (0, 0, 0, 0)), (0, 0, 0, 255)), False),
        (_with_dot(Image.new("I;16", (9, 9), 3000), 9000), False),
    ],
)
def test_flat_pixels(image, expected):
    assert is_flat(image) is expected


def test_an_animation_with_a_blank_first_frame_is_not_flat():
    frames = [Image.new("RGB", (9, 9), "white"), Image.new("RGB", (9, 9), "red")]
    frames[0].save(buffer := BytesIO(), format="GIF", save_all=True, append_images=frames[1:])
    assert not is_flat(Image.open(buffer))


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _image_files(session, *, uris: list[str]) -> tuple[str, list[dict]]:
    """A new dataset holding an image file of made-up content hash at each uri."""
    now, dataset_id = datetime.now(UTC), str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, :now, :now)"),
        {"id": dataset_id, "name": f"blank-test-{dataset_id}", "now": now},
    )
    files = [{"id": str(uuid4()), "sha256": uuid4().hex * 2, "dataset_id": dataset_id, "uri": uri} for uri in uris]
    for file in files:
        await session.execute(
            text(
                """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path, sha256,
                                     size, uri, date_loaded)
                   VALUES (:id, :dataset_id, 'a.png', 'image', 'png', :id, 'image/png', :id, :sha256, 1, :uri, :now)"""
            ),
            {**file, "now": now},
        )
    return dataset_id, files


async def test_blank_images_keep_exif_and_are_hidden_unless_filtered_for(session):
    dataset_id, files = await _image_files(session, uris=["file:///a", "file:///b", "file:///c"])
    user_id = str(uuid4())
    await session.execute(
        text(
            """INSERT INTO "user" (id, name, email, date_created, date_updated)
               VALUES (:id, 'Blank Test', :email, :now, :now)"""
        ),
        {"id": user_id, "email": f"blank-test-{user_id}@example.test", "now": datetime.now(UTC)},
    )
    blank, kept, plain = [file["sha256"] for file in files]
    await PostgresTagRepository(session).label(
        target_type=TagTargetType.CONTENT,
        target_ids=[kept],
        tag=BLANK_TAG,
        label=ModelTagType.NEGATIVE,
        source=TagSource.user(user_id),
    )
    assert await tag_blank_images(session, flat={blank: True, kept: True, plain: False}) == {blank}
    assert await tag_blank_images(session, flat={blank: False, kept: True}) == {blank}

    metadata = {"width": 9, "height": 9, "camera_make": "Fakon"}
    await _store_blank_images(session, blank=[(file, metadata) for file in files])
    images = PostgresImageRepository(session)

    async def found(**params) -> set[str]:
        request = BaseImageSearchParameters(page=1, datasets=[dataset_id], **params)
        return {image.id for image in (await images.search_images(request)).data}

    assert await found() == {kept, plain}
    assert await found(tags=[BLANK_TAG]) == {blank}
    stored = await images.get_image_by_id(blank)
    assert stored and stored.camera_make == "Fakon" and stored.embedding is None and stored.tags == [BLANK_TAG]


@pytest.mark.parametrize("step", ["embed_images", "detect_faces"])
async def test_steps_skip_blank_images(session, tmp_path, step):
    """Each step's producer tags and skips a blank image, and hands the others to its model."""
    pytest.importorskip("torch" if step == "embed_images" else "face")
    from cipher.orchestration import detect_faces, embed_images

    pictures = {
        "blank": Image.new("RGB", (100, 100), "white"),
        "photo": _with_dot(Image.new("RGB", (100, 100), "white"), (255, 0, 0)),
    }
    for name, picture in pictures.items():
        picture.save(tmp_path / f"{name}.png")
    dataset_id, (blank, photo) = await _image_files(session, uris=[(tmp_path / f"{n}.png").as_uri() for n in pictures])

    queue = asyncio.Queue()
    if step == "embed_images":
        import torch

        def preprocessor(**_) -> dict:
            return {"pixel_values": torch.zeros(1, 3, 2, 2)}

        await embed_images.queue_image_enrichments(session, dataset_id)
        await embed_images._producer(queue, session, 8, dataset_id, preprocessor, 64)
        _, _, items = queue.get_nowait()
    else:
        await detect_faces.queue_face_detection_enrichments(session, dataset_id)
        await detect_faces._producer(queue, session, 8, dataset_id, 64)
        _, items, failed, skipped = queue.get_nowait()
        assert (failed, skipped) == ({}, 1)
    assert [item.resource["id"] for item in items] == [photo["id"]]

    rows = await session.execute(
        text("SELECT enrichable_id, status, error_message FROM enrichment WHERE enrichable_id = ANY(:ids)"),
        {"ids": [blank["id"], photo["id"]]},
    )
    outcomes = {file_id: (status, message) for file_id, status, message in rows}
    assert outcomes[blank["id"]] == ("SKIPPED", "blank image") and outcomes[photo["id"]][0] == "PROCESSING"
    tags = await session.execute(text("SELECT tags FROM file WHERE id = :id"), {"id": blank["id"]})
    assert tags.scalar_one() == [BLANK_TAG]
