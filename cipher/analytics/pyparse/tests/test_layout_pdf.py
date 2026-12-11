from io import BytesIO

from pyparse.layout.pdf import _fold_nested, _lines, pdf_page_count, pdf_page_texts, read_pdf, write_pdf_overlay


def _block(x0: float, top: float, x1: float, bottom: float, line: str) -> dict:
    return {"x0": x0, "top": top, "x1": x1, "bottom": bottom, "lines": [line], "size": 10.0}


def test_block_inside_a_larger_block_is_folded_into_it():
    column = _block(50, 100, 300, 400, "column")
    callout = _block(60, 200, 200, 230, "callout")
    beside = _block(320, 100, 500, 150, "beside")
    blocks = _fold_nested([column, callout, beside])
    assert [block["lines"] for block in blocks] == [["column", "callout"], ["beside"]]


def _word(text: str, x0: float, x1: float, top: float = 100.0) -> dict:
    return {"text": text, "x0": x0, "x1": x1, "top": top, "bottom": top + 10}


def test_arabic_line_read_by_position_is_put_in_reading_order():
    """Letters ordered by position arrive back to front in Arabic (a Saudi Ministry of Health cover)."""
    words = [_word("ةحصلا", 100, 130), _word("ةرازو", 135, 165), _word(") ـه 1445 – 1444 (", 100, 200, top=120)]
    assert [line["text"] for line in _lines(words)] == ["وزارة الصحة", "( 1444 – 1445 هـ )"]


def test_left_to_right_line_is_unchanged():
    words = [_word("Annual", 100, 140), _word("report", 145, 185)]
    assert _lines(words)[0]["text"] == "Annual report"


def _three_page_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    sheet = canvas.Canvas(buffer, pagesize=(300, 300))
    for word in ("alpha", "bravo", "charlie"):
        sheet.drawString(50, 200, f"Page {word}")
        sheet.showPage()
    sheet.save()
    return buffer.getvalue()


def test_one_page_is_read_and_built_on_its_own():
    data = _three_page_pdf()
    assert pdf_page_count(data) == 3
    assert ["bravo" in text for text in pdf_page_texts(data)] == [False, True, False]
    layout = read_pdf(data, pages=[2])
    assert [(segment.anchor.page, segment.text) for segment in layout.segments] == [(2, "Page bravo")]
    built = write_pdf_overlay(data, layout, {layout.segments[0].id: "Page two"}, pages=[2])
    assert pdf_page_count(built) == 1
    assert "Page two" in pdf_page_texts(built)[0]
