"""Turn a PDF or image into page images, and find which PDF pages actually need OCR."""

import re
import threading
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener

register_heif_opener()

# The model tiles pages into <=9 640px crops, so rendering past ~2k px buys nothing.
DEFAULT_MAX_SIDE = 1600
# A page whose text layer has fewer word characters than this is treated as image-based.
DEFAULT_MIN_CHARS = 20

_WORD_CHAR_RE = re.compile(r"\w", re.UNICODE)
# Hebrew / Arabic-script letters (not their digits, which run left to right).
_RTL_WORD_RE = re.compile(r"[\u0590-\u05FF\u0600-\u065F\u066E-\u06EF\u06FA-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]{2,}")
# A page with at least this many right-to-left words, this share of them stored left to right, is unreadable.
MIN_RTL_WORDS = 10
MAX_REVERSED_RTL_SHARE = 0.2
# A text layer from a font with no character map reads as symbols (`!! # $ %`): under this share of its
# non-space characters are letters or digits (real pages, tables included, measure 0.6 and up).
MIN_ALNUM_SHARE = 0.5
MIN_INK_CHARS = 100
# pdfium is not thread-safe; page rendering runs in worker threads. Kreuzberg loads the same libpdfium.so
# (matched by name once pypdfium2 has loaded it), so its PDF calls in this process must hold the lock too.
PDFIUM_LOCK = threading.Lock()

Source = Path | bytes


def is_pdf(source: Source) -> bool:
    """Sniff the PDF magic bytes rather than trusting an extension.

    Like Acrobat and pdfium, the header may sit anywhere in the first 1024 bytes
    (e.g. a PDF saved with its HTTP response headers in front).
    """
    if isinstance(source, bytes):
        return b"%PDF-" in source[:1024]
    with open(source, "rb") as f:
        return b"%PDF-" in f.read(1024)


def _open_pdf(source: Source) -> pdfium.PdfDocument:
    return pdfium.PdfDocument(source if isinstance(source, bytes) else str(source))


def _open_image(source: Source) -> Image.Image:
    return Image.open(BytesIO(source) if isinstance(source, bytes) else source)


def _image_frames(image: Image.Image) -> list[Image.Image]:
    """Multi-page TIFFs are documents; every other raster (incl. animated GIF) is one page."""
    if image.format == "TIFF":
        return [frame.copy() for frame in ImageSequence.Iterator(image)]
    return [image]


def page_count(source: Source) -> int:
    """Number of pages (PDF) or frames (multi-page TIFF; 1 for other images)."""
    if is_pdf(source):
        with PDFIUM_LOCK:
            pdf = _open_pdf(source)
            try:
                return len(pdf)
            finally:
                pdf.close()
    return len(_image_frames(_open_image(source)))


def reversed_rtl_share(textpage: pdfium.PdfTextPage) -> tuple[int, float]:
    """(right-to-left words, share of them whose letters the text layer stores left to right).

    Some PDF writers (Chrome's print to PDF among them) store Arabic-script and Hebrew glyphs in
    visual order, so the text layer reads `واحد` as `دحاو` and lines back to front. In a correct
    layer each letter of such a word sits left of the one before it; the glyph boxes say which.
    """
    text = textpage.get_text_range()
    if len(text) != textpage.count_chars():
        return 0, 0.0
    reversed_words = total = 0
    for match in _RTL_WORD_RE.finditer(text):
        lefts = [textpage.get_charbox(index)[0] for index in range(match.start(), match.end())]
        steps = [after - before for before, after in zip(lefts, lefts[1:], strict=False)]
        rightward, leftward = sum(step > 0.1 for step in steps), sum(step < -0.1 for step in steps)
        if rightward != leftward:
            total += 1
            reversed_words += rightward > leftward
    return total, reversed_words / total if total else 0.0


def swapped_lam_alef(textpage: pdfium.PdfTextPage) -> int:
    """How many lam-alef ligatures the text layer spells alef-lam (`العالجية` for `العلاجية`).

    Both letters of a ligature come from one glyph, so they share a box; a real alef-lam is two glyphs.
    """
    text = textpage.get_text_range()
    if len(text) != textpage.count_chars():
        return 0
    return sum(
        textpage.get_charbox(match.start()) == textpage.get_charbox(match.start() + 1)
        for match in re.finditer("\u0627\u0644", text)
    )


def is_garbled(text: str) -> bool:
    """Whether a page's text layer is glyph codes rather than words (a font with no character map)."""
    ink = [char for char in text if not char.isspace()]
    return len(ink) >= MIN_INK_CHARS and sum(char.isalnum() for char in ink) / len(ink) < MIN_ALNUM_SHARE


def unreadable_pages(source: Source, min_chars: int = DEFAULT_MIN_CHARS) -> list[int]:
    """1-indexed PDF pages worth OCR: an unusable text layer.

    That is a (near) empty or garbled layer, right-to-left words stored backwards, or lam-alef ligatures
    spelled alef-lam.

    Reading the text layer is milliseconds per page, so this runs before any
    rendering or model call. Non-PDF sources are all image, so every frame counts.
    """
    if not is_pdf(source):
        return list(range(1, page_count(source) + 1))
    pages = []
    with PDFIUM_LOCK:
        pdf = _open_pdf(source)
        try:
            for index, page in enumerate(pdf, start=1):
                textpage = page.get_textpage()
                text = textpage.get_text_range()
                if len(_WORD_CHAR_RE.findall(text)) < min_chars or is_garbled(text):
                    pages.append(index)
                    continue
                rtl_words, reversed_share = reversed_rtl_share(textpage)
                letters_backwards = rtl_words >= MIN_RTL_WORDS and reversed_share >= MAX_REVERSED_RTL_SHARE
                if letters_backwards or swapped_lam_alef(textpage):
                    pages.append(index)
        finally:
            pdf.close()
    return pages


def pages_to_read(source: Source, pages: list[int] | None, scanned_only: bool) -> tuple[int, list[int] | None]:
    """`(total pages, 1-indexed pages to OCR)`; None means every page."""
    total = page_count(source)
    if scanned_only:
        pages = [page for page in unreadable_pages(source) if pages is None or page in pages]
    return total, pages


def _fit(image: Image.Image, max_side: int) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("RGB")
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return image


def render_pages(
    source: Source, pages: list[int] | None = None, max_side: int = DEFAULT_MAX_SIDE
) -> Iterator[tuple[int, Image.Image]]:
    """Yield `(page_number, RGB image)` for the requested 1-indexed pages (all when None)."""
    wanted = set(pages) if pages else None
    if not is_pdf(source):
        for index, frame in enumerate(_image_frames(_open_image(source)), start=1):
            if wanted is None or index in wanted:
                yield index, _fit(frame, max_side)
        return

    # Lazily, one page at a time: a 300-page scan rendered up front is gigabytes.
    with PDFIUM_LOCK:
        pdf = _open_pdf(source)
        total = len(pdf)
    try:
        for number in sorted(wanted) if wanted else range(1, total + 1):
            if not 1 <= number <= total:
                continue
            with PDFIUM_LOCK:
                page = pdf[number - 1]
                width, height = page.get_size()
                image = page.render(scale=max_side / max(width, height)).to_pil().convert("RGB")
            yield number, image
    finally:
        with PDFIUM_LOCK:
            pdf.close()
