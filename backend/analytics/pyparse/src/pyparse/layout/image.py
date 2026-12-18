"""Images (diagrams, screenshots, scanned pages): English drawn over the text OCR found, in place.

The text and its boxes come from OCR (`PageBlock`s on the file's extracted text), turned into segments
with `blocks_to_segments`: a paragraph is one segment, a group of short labels (a diagram's) one segment
per line, so each label is translated and set next to what it points at. Each translated segment is
whited out and its new text set in the same box, shrinking the font until it fits.
"""

import re
from io import BytesIO
from pathlib import Path

from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.layout import DocumentLayout, PageBlock, Segment, SegmentAnchor, TextLine

FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
MIN_FONT_PX = 8
# A block whose lines are all this short is a group of labels (a diagram's), not a wrapped paragraph.
MAX_LABEL_CHARS = 30


def _scaled(box: BoundingBox, size: tuple[float, float]) -> tuple[float, float, float, float]:
    width, height = size
    return (box.xmin * width, box.ymin * height, box.xmax * width, box.ymax * height)


_RTL = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")


def _rows(lines: list[TextLine]) -> list[tuple[str, BoundingBox]]:
    """Lines on the same row and next to each other joined into one label (OCR may split a label in words).

    Words are ordered right to left for Hebrew and Arabic-script text.
    """
    rows: list[list[TextLine]] = []
    for line in sorted(lines, key=lambda line: (line.box.ymin + line.box.ymax) / 2):
        height = line.box.ymax - line.box.ymin
        center = (line.box.ymin + line.box.ymax) / 2
        for row in rows:
            last = row[-1].box
            same_row = abs(center - (last.ymin + last.ymax) / 2) <= height / 2
            gap = max(
                line.box.xmin - max(item.box.xmax for item in row), min(item.box.xmin for item in row) - line.box.xmax
            )
            if same_row and gap <= 1.5 * height:
                row.append(line)
                break
        else:
            rows.append([line])
    labels = []
    for row in rows:
        rtl = bool(_RTL.search("".join(line.text for line in row)))
        ordered = sorted(row, key=lambda line: line.box.xmin, reverse=rtl)
        box = BoundingBox(
            xmin=min(line.box.xmin for line in row),
            ymin=min(line.box.ymin for line in row),
            xmax=max(line.box.xmax for line in row),
            ymax=max(line.box.ymax for line in row),
        )
        labels.append((" ".join(line.text.strip() for line in ordered), box))
    return labels


def blocks_to_segments(blocks: list[PageBlock], *, page_sizes: dict[int, tuple[float, float]]) -> list[Segment]:
    """OCR blocks as layout segments, boxes scaled from 0-1 to each page's size.

    A block whose lines are all short labels becomes one segment per line; any other block one segment
    with its lines joined.

    Args:
        blocks: The file's OCR blocks.
        page_sizes: Page number -> (width, height) in the writer's units (PDF points, image pixels).
    """
    segments = []
    for index, block in enumerate(blocks):
        if block.page not in page_sizes:
            continue
        size = page_sizes[block.page]
        path = f"page{block.page}#ocr{index}"
        lines = [line for line in block.lines if line.text.strip()]
        if len(lines) > 1 and max(len(line.text.strip()) for line in lines) <= MAX_LABEL_CHARS:
            for number, (text, box) in enumerate(_rows(lines)):
                segments.append(
                    Segment(
                        id=f"{path}l{number}",
                        text=text,
                        anchor=SegmentAnchor(path=f"{path}l{number}", page=block.page, bbox=_scaled(box, size)),
                    )
                )
            continue
        segments.append(
            Segment(
                id=path,
                text=" ".join(block.text.split()),
                anchor=SegmentAnchor(path=path, page=block.page, bbox=_scaled(block.box, size)),
            )
        )
    return segments


def _font(size: int):  # noqa: ANN202 -- PIL font
    from PIL import ImageFont  # noqa: PLC0415

    return ImageFont.truetype(str(FONT_PATH), size) if FONT_PATH.exists() else ImageFont.load_default(size)


def _fit(draw, text: str, width: float, height: float) -> tuple[list[str], int]:  # noqa: ANN001 -- ImageDraw
    """Wrapped lines and font size so `text` fits the box (never below MIN_FONT_PX)."""
    size = max(int(height), MIN_FONT_PX)
    while True:
        font = _font(size)
        lines: list[str] = []
        for paragraph in text.split("\n"):
            line = ""
            for word in paragraph.split():
                trial = f"{line} {word}".strip()
                if draw.textlength(trial, font=font) <= width or not line:
                    line = trial
                else:
                    lines.append(line)
                    line = word
            lines.append(line)
        fits_width = all(draw.textlength(line, font=font) <= width for line in lines)
        if (fits_width and len(lines) * size * 1.15 <= height + size * 0.2) or size <= MIN_FONT_PX:
            return lines, size
        size -= 1


def _set(draw, text: str, box: tuple[float, float, float, float]) -> None:  # noqa: ANN001 -- ImageDraw
    x0, y0, x1, y1 = box
    draw.rectangle((x0 - 1, y0 - 1, x1 + 1, y1 + 1), fill="white")
    lines, size = _fit(draw, text, x1 - x0, y1 - y0)
    font = _font(size)
    y = y0
    for line in lines:
        draw.text((x0, y), line, fill="black", font=font)
        y += size * 1.15


def write_image_overlay(data: bytes, layout: DocumentLayout, replacements: dict[str, str]) -> bytes:
    """The image with each replaced segment whited out and its new text drawn in place, in the same format."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    image = Image.open(BytesIO(data))
    image_format = image.format or "PNG"
    canvas = image.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    for segment in layout.segments:
        text = replacements.get(segment.id)
        if text is None or segment.anchor.bbox is None:
            continue
        _set(draw, text, segment.anchor.bbox)
    out = BytesIO()
    canvas.save(out, format=image_format if image_format in {"PNG", "JPEG", "WEBP", "TIFF", "BMP", "GIF"} else "PNG")
    return out.getvalue()
