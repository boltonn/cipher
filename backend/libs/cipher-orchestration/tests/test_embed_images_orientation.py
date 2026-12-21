from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("setfitcv")

from cipher.orchestration.embed_images import _sync_prepare_image  # noqa: E402

ROTATE_90_CW = 6


def fake_preprocessor(*, images: Image.Image, return_tensors: str) -> dict:
    return {"pixel_values": images}


def test_prepare_image_stores_and_embeds_the_upright_photo(tmp_path: Path):
    stored = Image.new("RGB", (400, 200), (0, 0, 255))
    exif = Image.Exif()
    exif[0x0112] = ROTATE_90_CW
    buffer = BytesIO()
    stored.save(buffer, format="JPEG", exif=exif)
    path = tmp_path / "sideways.jpg"
    path.write_bytes(buffer.getvalue())

    prepared = _sync_prepare_image(path.as_uri(), fake_preprocessor, 64)

    assert not isinstance(prepared, Exception)
    assert isinstance(prepared.pixel_values, Image.Image)
    assert (prepared.metadata["width"], prepared.metadata["height"]) == (200, 400)
    assert prepared.metadata["orientation"] == ROTATE_90_CW
    assert prepared.pixel_values.size == (200, 400)
