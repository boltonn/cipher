"""Image bytes as what a viewer or a vision model needs: a resized, upright JPEG (the `images` extra)."""

import base64
from io import BytesIO

from PIL import Image, ImageOps


def _open(data: bytes) -> Image.Image:
    """Open image bytes lazily; HEIC/HEIF decode when pillow-heif is installed."""
    try:
        from pillow_heif import register_heif_opener  # noqa: PLC0415 -- optional

        register_heif_opener()
    except ImportError:  # pragma: no cover - HEIC just won't decode
        pass
    return Image.open(BytesIO(data))


def upright(image: Image.Image) -> Image.Image:
    """An opened image turned the way its EXIF orientation says a viewer shows it.

    Every stored box, landmark and size is relative to this orientation, so every step reads images through it.
    """
    return ImageOps.exif_transpose(image)


def open_upright(data: bytes) -> Image.Image:
    """Decode image bytes as a viewer shows them: EXIF orientation applied, RGB."""
    return upright(_open(data)).convert("RGB")


def resized_jpeg(data: bytes, *, max_side: int, quality: int = 85) -> bytes:
    """A JPEG of an image, upright (EXIF), its longer side at most `max_side`.

    JPEGs decode straight at a reduced scale (`draft`), so shrinking a phone photo costs a fraction of a full
    decode; the longer side may come out up to 10% under `max_side` for that. HEIC/HEIF decode when
    pillow-heif is installed.

    Raises:
        ValueError: The bytes are not an image Pillow can read.
    """
    try:
        img = _open(data)
        # draft decodes at 1/2, 1/4 or 1/8 scale while both sides stay >= the box: give it the image's
        # proportions, and accept up to 10% under max_side so a 4032 px photo still halves for 2048
        scale = 0.9 * max_side / max(img.size)
        img.draft("RGB", (round(img.width * scale), round(img.height * scale)))
        img = upright(img).convert("RGB")
        img.thumbnail((max_side, max_side))
        buffer = BytesIO()
        img.save(buffer, format="JPEG", quality=quality)
    except Exception as exc:  # noqa: BLE001 -- any decode failure is "not an image"
        raise ValueError(f"Could not decode image: {exc}") from exc
    return buffer.getvalue()


def jpeg_data_url(jpeg: bytes) -> str:
    """JPEG bytes as a `data:` URL (how an image is sent to a chat-completions model)."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
