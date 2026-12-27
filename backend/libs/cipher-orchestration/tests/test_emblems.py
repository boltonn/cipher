from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest_asyncio
from PIL import Image, ImageDraw

from cipher.datastores.postgres.repositories.emblem import hamming
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.user import UserTable
from cipher.orchestration.emblems import emblem_candidates, has_colours, name_windows, perceptual_hash
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.image import IMAGE_EMBEDDING_DIMENSION
from cipher.schemas.identity.emblem import EMBLEM_TAG
from cipher.schemas.interaction.tag import TagSource, TagTargetType


def _logo(size: int, *, colour: tuple[int, int, int] = (20, 60, 200)) -> Image.Image:
    image = Image.new("RGB", (size * 2, size), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((size // 8, size // 8, size - size // 8, size - size // 8), fill=colour)
    draw.rectangle((size + size // 4, size // 3, 2 * size - size // 8, 2 * size // 3), fill=(200, 30, 30))
    return image


def test_perceptual_hash_survives_resizing_but_not_a_different_mark():
    original, resized = perceptual_hash(_logo(120)), perceptual_hash(_logo(48))
    other = perceptual_hash(_logo(120).transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    assert len(original) == 16
    assert hamming(original, resized) <= 4
    assert hamming(original, other) > 16


def test_two_colour_strips_are_not_emblems():
    strip = Image.new("RGB", (200, 40), "white")
    ImageDraw.Draw(strip).rectangle((0, 0, 100, 40), fill="black")
    assert not has_colours(strip)
    assert has_colours(_logo(64))


def test_name_windows_cover_wordmarks_split_across_lines():
    windows = name_windows("WEXLEY\nHoldings Ltd.\n est. 1902")
    assert "wexley holdings ltd" in windows
    assert "wexley holdings" in windows
    assert "est" not in windows  # shorter than a name worth matching
    assert name_windows("") == set()


def test_symbol_and_wordmark_of_one_organization_merge_but_neighbours_do_not():
    from pyprompt.schemas import LlmEmblem

    from cipher.orchestration.emblems import merge_marks

    symbol = LlmEmblem(box_2d=[100, 100, 300, 200], kind="logo", text="W", organization="Wexley Holdings")
    wordmark = LlmEmblem(box_2d=[110, 210, 290, 600], kind="logo", text="WEXLEY", organization="Wexley Holdings")
    neighbour = LlmEmblem(box_2d=[100, 620, 300, 900], kind="logo", text="", organization="Tallowmere Rovers")
    merged = merge_marks([symbol, wordmark, neighbour])
    assert [mark.box_2d for mark in merged] == [[100, 100, 300, 600], [100, 620, 300, 900]]
    assert merged[0].text == "W WEXLEY"


def test_a_mark_covering_most_of_the_image_is_the_whole_image():
    from pyprompt.schemas import LlmEmblem

    from cipher.orchestration.emblems import crop, mark_box
    from cipher.schemas.identity.emblem import WHOLE_IMAGE

    assert mark_box(LlmEmblem(box_2d=[20, 10, 990, 980], kind="logo", text="", organization="")) == WHOLE_IMAGE
    box = mark_box(LlmEmblem(box_2d=[0, 500, 250, 1000], kind="logo", text="", organization=""))
    assert box == {"x": 0.5, "y": 0.0, "width": 0.5, "height": 0.25}
    assert crop(Image.new("RGB", (400, 200)), box).size == (200, 50)


def test_name_score_reads_the_owner_the_emblem_names():
    from cipher.orchestration.emblems import name_score

    def score(key: str, read: str, suggested: str = "") -> float:
        return name_score(key, wordmark=read.split(" "), suggested=suggested)

    assert score("tallowmere university", "tallowmere") == 0.8
    assert score("tallowmere mens soccer", "tallowmere soccer") == 0.75
    assert score("tallowmere athletics", "tallowmere") == 0.0
    assert score("soccer", "tallowmere soccer") == 0.0
    assert score("tallowmere rovers", "tallowmere rovers fc") > 0.8
    assert score("wexley holdings", "anything", suggested="wexley holdings") == 0.9


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def test_candidates_look_like_an_emblem_or_were_labelled_one(session):
    """What `find-emblems` starts the language model for: with none, it never starts."""
    now, dataset_id, user_id = datetime.now(UTC), str(uuid4()), str(uuid4())
    name = f"emblem-test-{dataset_id}"
    session.add(DatasetTable(id=dataset_id, name=name, date_created=now, date_last_updated=now))
    session.add(UserTable(id=user_id, name="Emblem Test", email=f"emblem-test-{user_id}@example.test"))
    await session.flush()

    async def image(*, likeness: float, width: int = 200, height: int = 100, label: ModelTagType | None = None) -> str:
        sha256 = uuid4().hex * 2
        embedding = [likeness, *[0.0] * (IMAGE_EMBEDDING_DIMENSION - 1)]
        session.add(ImageTable(id=sha256, width=width, height=height, embedding=embedding, dataset_ids=[dataset_id]))
        file = {"filename": "a.png", "filetype_group": "image", "filetype": "png", "mime_type": "image/png", "size": 1}
        session.add(FileTable(dataset_id=dataset_id, md5="0" * 32, path=sha256, sha256=sha256, uri="file:///a", **file))
        await session.flush()
        if label:
            await PostgresTagRepository(session).label(
                target_type=TagTargetType.CONTENT,
                target_ids=[sha256],
                tag=EMBLEM_TAG,
                label=label,
                source=TagSource.user(user_id),
            )
        return sha256

    looks_alike = SimpleNamespace(threshold=0.5, model_name="fake-clip", score=lambda embedding: float(embedding[0]))

    async def candidates() -> set[str]:
        rows = await emblem_candidates(session, dataset_id=dataset_id, clip_filter=looks_alike)  # ty: ignore
        return {row.id for row in rows}

    await image(likeness=0.1)
    await image(likeness=0.9, width=20, height=20)
    await image(likeness=0.9, width=900, height=100)
    await image(likeness=0.9, label=ModelTagType.NEGATIVE)
    assert await candidates() == set()

    logo, drawn = await image(likeness=0.9), await image(likeness=0.1, label=ModelTagType.POSITIVE)
    assert await candidates() == {logo, drawn}
