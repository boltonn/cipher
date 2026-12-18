"""PDFs with a text layer: text blocks with their page and box, and an English overlay written on top.

Blocks are built from pdfplumber's words: words on one baseline make a line, lines close below each
other and overlapping horizontally make a block. The overlay keeps the original page (vector art,
images, everything) and adds a layer that whites out each translated block and sets the new text in
it, shrinking the font until it fits -- boxes never move. Scanned pages have no text layer and get
no blocks; neither do pages the caller names in `skip_pages` (read through OCR because their text
layer is unusable, e.g. right-to-left text stored backwards). A block lying inside a larger one (a
caption or callout within a text column) is folded into it, so the overlay never prints twice there.
Right-to-left lines are put in reading order with the Unicode bidi algorithm.
"""

import re
from collections.abc import Collection
from io import BytesIO
from pathlib import Path

from cipher.schemas.content.layout import DocumentLayout, Segment, SegmentAnchor

FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
LINE_TOLERANCE = 3.0
BLOCK_GAP = 0.9
MIN_FONT = 4.0
NESTED_SHARE = 0.8
_RTL_LETTER = re.compile(r"[\u0590-\u05FF\u0600-\u065F\u066E-\u06EF\u06FA-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]")
_LTR_LETTER = re.compile(r"[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]")


def _reading_order(text: str) -> str:
    """A line pdfplumber read left to right, in reading order: right-to-left runs turned round (bidi).

    pdfplumber orders characters by position, so Arabic-script and Hebrew come out letters and words
    back to front (`ةحصلا ةرازو` for `وزارة الصحة`); a line mostly in those scripts reads right to left.
    """
    rtl = len(_RTL_LETTER.findall(text))
    if not rtl:
        return text
    from bidi import get_display

    display = get_display(text, base_dir="R" if rtl >= len(_LTR_LETTER.findall(text)) else "L")
    return display if isinstance(display, str) else display.decode()


def _lines(words: list[dict]) -> list[dict]:
    lines: list[dict] = []
    for word in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        for line in lines:
            if abs(line["top"] - word["top"]) <= LINE_TOLERANCE and word["x0"] - line["x1"] < 3 * (
                word["bottom"] - word["top"]
            ):
                line.update(x1=max(line["x1"], word["x1"]), bottom=max(line["bottom"], word["bottom"]))
                line["words"].append(word)
                break
        else:
            lines.append({**{k: word[k] for k in ("x0", "x1", "top", "bottom")}, "words": [word]})
    for line in lines:
        ordered = sorted(line["words"], key=lambda w: w["x0"])
        line["text"] = _reading_order(" ".join(w["text"] for w in ordered))
    return sorted(lines, key=lambda line: (line["top"], line["x0"]))


def _blocks(lines: list[dict]) -> list[dict]:
    blocks: list[dict] = []
    for line in lines:
        height = line["bottom"] - line["top"]
        for block in reversed(blocks[-4:]):
            overlap = min(block["x1"], line["x1"]) - max(block["x0"], line["x0"])
            if 0 <= line["top"] - block["bottom"] <= BLOCK_GAP * height and overlap > 0:
                block.update(x0=min(block["x0"], line["x0"]), x1=max(block["x1"], line["x1"]), bottom=line["bottom"])
                block["lines"].append(line["text"])
                block["size"] = min(block["size"], height)
                break
        else:
            blocks.append(
                {**{k: line[k] for k in ("x0", "x1", "top", "bottom")}, "lines": [line["text"]], "size": height}
            )
    return _fold_nested(blocks)


def _area(x0: float, top: float, x1: float, bottom: float) -> float:
    return max(x1 - x0, 0.0) * max(bottom - top, 0.0)


def _fold_nested(blocks: list[dict]) -> list[dict]:
    """Merge each block that lies mostly (by area) inside a larger block into that block."""
    by_size = sorted(blocks, key=lambda b: _area(b["x0"], b["top"], b["x1"], b["bottom"]), reverse=True)
    kept: list[dict] = []
    for block in by_size:
        area = _area(block["x0"], block["top"], block["x1"], block["bottom"]) or 1.0
        for outer in kept:
            inside = _area(
                max(outer["x0"], block["x0"]),
                max(outer["top"], block["top"]),
                min(outer["x1"], block["x1"]),
                min(outer["bottom"], block["bottom"]),
            )
            if inside / area >= NESTED_SHARE:
                outer.setdefault("nested", []).append(block)
                break
        else:
            kept.append(block)
    for outer in kept:
        if nested := outer.pop("nested", None):
            rows = [(outer["top"], line) for line in outer["lines"]]
            rows += [(inner["top"], line) for inner in nested for line in inner["lines"]]
            outer["lines"] = [line for _, line in sorted(rows, key=lambda row: row[0])]
            outer["size"] = min(outer["size"], *(inner["size"] for inner in nested))
    return sorted(kept, key=lambda b: (b["top"], b["x0"]))


def read_pdf(data: bytes, *, skip_pages: Collection[int] = (), pages: Collection[int] | None = None) -> DocumentLayout:
    """Text blocks of every page with a usable text layer, in reading order, anchored by page and box (points).

    Args:
        data: The PDF.
        skip_pages: 1-indexed pages whose text layer is not to be used (the OCR'd ones).
        pages: Only these 1-indexed pages (all when None).
    """
    import pdfplumber

    segments = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        wanted = range(1, len(pdf.pages) + 1) if pages is None else sorted(set(pages))
        for number in wanted:
            if number in skip_pages or not 1 <= number <= len(pdf.pages):
                continue
            page = pdf.pages[number - 1]
            words = page.extract_words(keep_blank_chars=False, use_text_flow=True)
            for index, block in enumerate(_blocks(_lines(words))):
                path = f"page{number}#b{index}"
                segments.append(
                    Segment(
                        id=path,
                        text="\n".join(block["lines"]),
                        anchor=SegmentAnchor(
                            path=path, page=number, bbox=(block["x0"], block["top"], block["x1"], block["bottom"])
                        ),
                    )
                )
    return DocumentLayout(filetype="pdf", segments=segments)


def _wrap(text: str, width: float, size: float, measure) -> list[str]:  # noqa: ANN001 -- stringWidth partial
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            trial = f"{line} {word}".strip()
            if measure(trial, size) <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def _set_text(
    sheet,  # noqa: ANN001 -- reportlab Canvas
    text: str,
    box: tuple[float, float, float, float],
    *,
    page_height: float,
    lines_in_source: int,
    font: str,
) -> None:
    """White out `box` and set `text` in it, shrinking the font until it fits."""
    from reportlab.pdfbase import pdfmetrics

    x0, top, x1, bottom = box
    box_width, box_height = x1 - x0, bottom - top
    size = max(min(box_height / max(lines_in_source, 1), 14.0), MIN_FONT)
    while size > MIN_FONT:
        lines = _wrap(text, box_width, size, lambda s, z: pdfmetrics.stringWidth(s, font, z))
        if len(lines) * size * 1.15 <= box_height + size * 0.3:
            break
        size -= 0.5
    lines = _wrap(text, box_width, size, lambda s, z: pdfmetrics.stringWidth(s, font, z))
    sheet.setFillColorRGB(1, 1, 1)
    sheet.rect(x0 - 1, page_height - bottom - 1, box_width + 2, box_height + 2, stroke=0, fill=1)
    sheet.setFillColorRGB(0, 0, 0)
    sheet.setFont(font, size)
    y = page_height - top - size
    for line in lines:
        sheet.drawString(x0, y, line)
        y -= size * 1.15


def pdf_page_texts(data: bytes) -> list[str]:
    """Each page's text layer, in page order (to find which page a passage is on; pdfium, ~7 ms a page)."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    pdf = pdfium.PdfDocument(data)
    try:
        return [page.get_textpage().get_text_range() for page in pdf]
    finally:
        pdf.close()


def pdf_page_count(data: bytes) -> int:
    """How many pages the PDF has."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    pdf = pdfium.PdfDocument(data)
    try:
        return len(pdf)
    finally:
        pdf.close()


def write_pdf_overlay(
    data: bytes, layout: DocumentLayout, replacements: dict[str, str], *, pages: Collection[int] | None = None
) -> bytes:
    """The PDF with each replaced block whited out and its new text set in the same box.

    With `pages`, only those 1-indexed pages, as a PDF of their own.
    """
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font = "Helvetica"
    if FONT_PATH.exists():
        pdfmetrics.registerFont(TTFont("DejaVuSans", str(FONT_PATH)))
        font = "DejaVuSans"
    if pages is None:
        writer = PdfWriter(clone_from=BytesIO(data))
        numbers = list(range(1, len(writer.pages) + 1))
    else:
        reader = PdfReader(BytesIO(data))
        numbers = [number for number in sorted(set(pages)) if 1 <= number <= len(reader.pages)]
        writer = PdfWriter()
        for number in numbers:
            writer.add_page(reader.pages[number - 1])
    by_page: dict[int, list[tuple[Segment, tuple[float, float, float, float]]]] = {}
    for segment in layout.segments:
        if segment.id in replacements and segment.anchor.page and segment.anchor.bbox:
            by_page.setdefault(segment.anchor.page, []).append((segment, segment.anchor.bbox))
    for number, page in zip(numbers, writer.pages, strict=True):
        if number in by_page:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            buffer = BytesIO()
            sheet = canvas.Canvas(buffer, pagesize=(width, height))
            for segment, bbox in by_page[number]:
                _set_text(
                    sheet,
                    replacements[segment.id],
                    bbox,
                    page_height=height,
                    lines_in_source=segment.text.count("\n") + 1,
                    font=font,
                )
            sheet.save()
            page.merge_page(PdfReader(BytesIO(buffer.getvalue())).pages[0])
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
