from io import BytesIO

from PIL import Image

from cipher.utils.images import open_upright, resized_jpeg

RED, BLUE = (255, 0, 0), (0, 0, 255)
ROTATE_90_CW = 6


def sideways_jpeg() -> bytes:
    """A 40x20 JPEG stored sideways (red left half, blue right) whose EXIF says turn it 90° clockwise."""
    image = Image.new("RGB", (40, 20), BLUE)
    image.paste(RED, (0, 0, 20, 20))
    exif = Image.Exif()
    exif[0x0112] = ROTATE_90_CW
    buffer = BytesIO()
    image.save(buffer, format="JPEG", exif=exif, quality=95)
    return buffer.getvalue()


def is_close(pixel: float | tuple[int, ...] | None, color: tuple[int, int, int]) -> bool:
    assert isinstance(pixel, tuple)
    return all(abs(a - b) < 40 for a, b in zip(pixel, color, strict=True))


def test_open_upright_applies_exif_orientation():
    image = open_upright(sideways_jpeg())
    assert image.size == (20, 40)
    assert is_close(image.getpixel((10, 5)), RED)
    assert is_close(image.getpixel((10, 35)), BLUE)


def test_resized_jpeg_is_upright():
    image = Image.open(BytesIO(resized_jpeg(sideways_jpeg(), max_side=40)))
    assert image.size == (20, 40)
    assert is_close(image.getpixel((10, 5)), RED)
