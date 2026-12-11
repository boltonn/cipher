from io import BytesIO

import pytest

pytest.importorskip("PIL")

from PIL import Image  # noqa: E402
from pyparse.layout import blocks_to_segments, write_image_overlay  # noqa: E402

from cipher.schemas._base.detection import BoundingBox  # noqa: E402
from cipher.schemas.content.layout import DocumentLayout, PageBlock, TextLine  # noqa: E402


def box(x0: float, y0: float, x1: float, y1: float) -> BoundingBox:
    return BoundingBox(xmin=x0, ymin=y0, xmax=x1, ymax=y1)


PARAGRAPH = PageBlock(
    page=1,
    text="Первая строка абзаца, довольно длинная\nи вторая строка",
    box=box(0.1, 0.1, 0.9, 0.2),
    lines=[
        TextLine(text="Первая строка абзаца, довольно длинная", box=box(0.1, 0.1, 0.9, 0.15)),
        TextLine(text="и вторая строка", box=box(0.1, 0.15, 0.5, 0.2)),
    ],
)
# Two labels, the first split by OCR into two words on one row (Farsi: right to left).
LABELS = PageBlock(
    page=1,
    text="کاربرد\nلایه\nلایه شبکه",
    box=box(0.1, 0.5, 0.5, 0.7),
    lines=[
        TextLine(text="کاربرد", box=box(0.1, 0.5, 0.2, 0.55)),
        TextLine(text="لایه", box=box(0.22, 0.5, 0.3, 0.55)),
        TextLine(text="لایه شبکه", box=box(0.1, 0.6, 0.3, 0.65)),
    ],
)


def test_paragraph_is_one_segment_and_labels_one_per_row():
    segments = blocks_to_segments([PARAGRAPH, LABELS], page_sizes={1: (1000, 1000)})
    assert [s.text for s in segments] == [
        "Первая строка абзаца, довольно длинная и вторая строка",
        "لایه کاربرد",
        "لایه شبکه",
    ]
    assert segments[0].anchor.bbox == pytest.approx((100, 100, 900, 200))
    assert segments[1].anchor.bbox == pytest.approx((100, 500, 300, 550))


def test_image_overlay_whites_out_and_keeps_format():
    source = Image.new("RGB", (400, 200), "navy")
    buffer = BytesIO()
    source.save(buffer, format="JPEG")
    layout = DocumentLayout(filetype="jpeg", segments=blocks_to_segments([PARAGRAPH], page_sizes={1: (400, 200)}))
    out = Image.open(BytesIO(write_image_overlay(buffer.getvalue(), layout, {layout.segments[0].id: "First line"})))
    assert out.format == "JPEG"
    assert out.size == (400, 200)
    corner = out.convert("RGB").getpixel((355, 36))  # inside the block, past the text: white
    assert min(corner) > 240
