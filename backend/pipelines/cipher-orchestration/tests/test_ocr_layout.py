import pytest

from cipher.orchestration.ocr import _locate_blocks
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.layout import PageBlock

BOX = BoundingBox(xmin=0.1, ymin=0.1, xmax=0.9, ymax=0.2)


def block(text: str) -> PageBlock:
    return PageBlock(page=1, text=text, box=BOX)


def test_blocks_found_in_page_text_despite_line_breaks():
    page = "## Заголовок\n\nПервая строка и вторая строка абзаца.\n\n| a | b |"
    located = _locate_blocks(
        [block("Заголовок"), block("Первая строка\nи вторая строка абзаца."), block("a b c")], page, 100
    )
    assert [(b.start_offset, b.end_offset) for b in located] == [(103, 112), (114, 151), (None, None)]
    assert page[located[1].start_offset - 100 : located[1].end_offset - 100] == "Первая строка и вторая строка абзаца."


def test_label_groups_per_image_page_and_per_pdf_block():
    from cipher.orchestration.translate import _label_groups
    from cipher.schemas.content.layout import DocumentLayout, Segment, SegmentAnchor

    def segment(segment_id: str, text: str) -> Segment:
        return Segment(id=segment_id, text=text, anchor=SegmentAnchor(path=segment_id, page=1))

    layout = DocumentLayout(
        filetype="png",
        segments=[
            segment("page1#ocr0", "پایدار کننده"),
            segment("page1#ocr1l0", "سکان بالایی"),
            segment("page1#ocr1l1", "سکان پایینی"),
            segment("page1#ocr2", "A long paragraph that is not a label at all, well past thirty characters."),
            segment("page1#b0", "text layer block"),
        ],
    )
    assert _label_groups(layout, whole_page=True) == [["page1#ocr0", "page1#ocr1l0", "page1#ocr1l1"]]
    assert _label_groups(layout, whole_page=False) == [["page1#ocr1l0", "page1#ocr1l1"]]


def test_correction_moves_blocks_and_marks_the_changed_one():
    from cipher.orchestration.correct_text import _carry_layout
    from cipher.schemas.content.text_correction import TextCorrection

    old = "Heading\n\nTeh first paragraph.\n\nSecond one."
    new = "Heading\n\nThe first paragraph here.\n\nSecond one."
    blocks = [
        block("Heading").model_copy(update={"start_offset": 0, "end_offset": 7}),
        block("Teh first paragraph.").model_copy(update={"start_offset": 9, "end_offset": 29}),
        block("Second one.").model_copy(update={"start_offset": 31, "end_offset": 42}),
    ]
    carried = _carry_layout(TextCorrection(old, new), blocks)
    assert [(b.text, b.is_corrected) for b in carried] == [
        ("Heading", False),
        ("The first paragraph here.", True),
        ("Second one.", False),
    ]
    assert new[carried[2].start_offset : carried[2].end_offset] == "Second one."


def test_label_english_matched_by_number():
    from cipher.orchestration.translate import _numbered_english

    sources = ["Логически", "план", "План за", "действие", "OK", "OK", "Сценарии"]
    english = "1. Logical\n2. view\n4. Action plan\n3. Action plan\n5. OK\n6. OK"
    assert _numbered_english(sources, english) == ["Logical", "view", "Action plan", "", "OK", "OK", None]


def test_moved_block_carries_its_lines():
    from cipher.orchestration.correct_text import move_block
    from cipher.schemas._base.detection import BoundingBox
    from cipher.schemas.content.layout import PageBlock, TextLine

    block = PageBlock(
        page=1,
        text="a\nb",
        box=BoundingBox(xmin=0.1, ymin=0.1, xmax=0.3, ymax=0.3),
        lines=[TextLine(text="b", box=BoundingBox(xmin=0.2, ymin=0.2, xmax=0.3, ymax=0.3))],
    )
    moved = move_block(block, BoundingBox(xmin=0.5, ymin=0.5, xmax=0.9, ymax=0.7))
    assert moved.is_corrected
    line = moved.lines[0].box
    assert (line.xmin, line.ymin, line.xmax, line.ymax) == pytest.approx((0.7, 0.6, 0.9, 0.7))
