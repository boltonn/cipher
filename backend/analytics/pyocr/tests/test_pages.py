from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pyocr.pages import (
    is_garbled,
    page_count,
    render_pages,
    reversed_rtl_share,
    swapped_lam_alef,
    unreadable_pages,
)


def _image_page_pdf() -> bytes:
    pdf = pdfium.PdfDocument.new()
    image = pdfium.PdfImage.new(pdf)
    image.set_bitmap(pdfium.PdfBitmap.from_pil(Image.new("RGB", (400, 500), "white")))
    image.set_matrix(pdfium.PdfMatrix().scale(612, 792))
    page = pdf.new_page(612, 792)
    page.insert_obj(image)
    page.gen_content()
    pdf.new_page(612, 792)
    buffer = BytesIO()
    pdf.save(buffer)
    return buffer.getvalue()


def test_pdf_pages_without_text_layer_are_scanned():
    data = _image_page_pdf()
    assert page_count(data) == 2
    assert unreadable_pages(data) == [1, 2]


def test_render_respects_page_selection_and_max_side():
    rendered = list(render_pages(_image_page_pdf(), pages=[2], max_side=800))
    assert [number for number, _ in rendered] == [2]
    assert max(rendered[0][1].size) == 800


def test_multipage_tiff_frames_are_pages():
    buffer = BytesIO()
    frames = [Image.new("RGB", (3000, 1000), "white"), Image.new("RGB", (100, 100), "black")]
    frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:])
    data = buffer.getvalue()
    assert unreadable_pages(data) == [1, 2]
    (number, image), _ = list(render_pages(data, max_side=1600))
    assert number == 1 and image.size == (1600, 533)


FIXTURES = Path(__file__).parent / "fixtures"


def test_rtl_text_stored_backwards_needs_ocr():
    """The same Farsi text from Chrome (letters left to right) and LibreOffice (لایه ligatures read الیه)."""
    assert reversed_rtl_share(pdfium.PdfDocument(FIXTURES / "rtl_chrome.pdf")[0].get_textpage())[1] > 0.5
    libreoffice = pdfium.PdfDocument(FIXTURES / "rtl_libreoffice.pdf")[0].get_textpage()
    assert reversed_rtl_share(libreoffice)[1] == 0
    assert unreadable_pages(FIXTURES / "rtl_chrome.pdf") == [1]
    assert unreadable_pages(FIXTURES / "rtl_libreoffice.pdf") == [1]


def _first_textpage(path: Path) -> pdfium.PdfTextPage:
    return pdfium.PdfDocument(path)[0].get_textpage()


def test_lam_alef_spelled_alef_lam_needs_ocr():
    """Ministry of Health pages: ligatures read alef-lam (العالجية); real alef-lam letters are two glyphs."""
    swapped = FIXTURES / "rtl_lam_alef_swapped.pdf"
    assert swapped_lam_alef(pdfium.PdfDocument(swapped)[0].get_textpage()) > 0
    assert unreadable_pages(swapped) == [1]
    assert unreadable_pages(FIXTURES / "rtl_arabic_report.pdf") == []


def test_glyph_codes_with_no_character_map_are_garbled():
    garbled = (
        "!! # $ ! \" $% # &'( ) *+ ! .+ 5 <%. =) > \" #$ % 1 23 3 5 6 5 %. 6 : & -./ 9,):$ .; ' + . '( 7 8, 4 " * 3
    )
    assert is_garbled(garbled)
    assert not is_garbled("Quarterly revenue | 2023 | 2024 |\n| 1,204.5 | 1,388.0 | +15% |\n" * 4)
    assert not is_garbled("$% #")  # too little text to judge


def test_photo_is_read_upright_by_its_exif_orientation():
    from io import BytesIO

    from PIL import Image
    from pyocr.pages import render_pages

    photo = Image.new("RGB", (40, 20))
    exif = photo.getexif()
    exif[0x0112] = 6  # shown turned a quarter clockwise
    buffer = BytesIO()
    photo.save(buffer, format="JPEG", exif=exif.tobytes())
    assert [image.size for _, image in render_pages(buffer.getvalue())] == [(20, 40)]


@pytest.mark.parametrize(
    ("rotation", "expected"),
    [(0, (0.0, 0.0, 0.1, 0.2)), (90, (0.0, 0.9, 0.2, 1.0)), (180, (0.9, 0.8, 1.0, 1.0)), (270, (0.8, 0.0, 1.0, 0.1))],
)
def test_turned_page_boxes_land_on_the_stored_page(rotation, expected):
    """A box over the upright page's top-left corner (10% wide, 20% tall) on a 400x200 stored page."""
    from pyocr.indra import _box

    width, height = (200, 400) if rotation % 180 else (400, 200)
    box = _box([0, 0, width * 0.1, height * 0.2], 400, 200, rotation)
    assert tuple(round(box[key], 3) for key in ("xmin", "ymin", "xmax", "ymax")) == expected
