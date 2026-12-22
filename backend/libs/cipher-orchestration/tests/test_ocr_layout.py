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


def placed(text: str, start: int, *, ymin: float, page: int = 1) -> PageBlock:
    box = BoundingBox(xmin=0.1, ymin=ymin, xmax=0.9, ymax=ymin + 0.05)
    return PageBlock(page=page, text=text, box=box, start_offset=start, end_offset=start + len(text))


TEXT = "Heading\n\nnoise ~~\n\nLast line."
LAYOUT = [placed("Heading", 0, ymin=0.1), placed("noise ~~", 9, ymin=0.3), placed("Last line.", 19, ymin=0.5)]


def test_removed_block_takes_its_text_and_one_break():
    from cipher.orchestration.correct_text import _shift_layout, without_block
    from cipher.schemas.content.text_correction import TextCorrection

    content = without_block(TEXT, LAYOUT[1])
    assert content == "Heading\n\nLast line."
    assert without_block(TEXT, LAYOUT[2]) == "Heading\n\nnoise ~~"
    rest = _shift_layout(TextCorrection(TEXT, content), [LAYOUT[0], LAYOUT[2]])
    assert [content[b.start_offset : b.end_offset] for b in rest] == ["Heading", "Last line."]


@pytest.mark.parametrize(
    ("ymin", "page", "expected_text", "expected_order"),
    [
        (0.4, 1, "Heading\n\nnoise ~~\n\nMissed\n\nLast line.", ["Heading", "noise ~~", "Missed", "Last line."]),
        (0.05, 1, "Missed\n\nHeading\n\nnoise ~~\n\nLast line.", ["Missed", "Heading", "noise ~~", "Last line."]),
        (0.1, 2, "Heading\n\nnoise ~~\n\nLast line.\n\nMissed", ["Heading", "noise ~~", "Last line.", "Missed"]),
    ],
)
def test_added_block_reads_where_it_was_drawn(ymin, page, expected_text, expected_order):
    from cipher.orchestration.correct_text import with_block

    box = BoundingBox(xmin=0.1, ymin=ymin, xmax=0.5, ymax=ymin + 0.02)
    content, layout = with_block(TEXT, LAYOUT, block=PageBlock(page=page, text="Missed", box=box))
    assert content == expected_text
    assert [content[b.start_offset : b.end_offset] for b in layout] == expected_order
    assert [b.text for b in layout] == expected_order


def test_removing_the_only_block_leaves_no_text():
    from cipher.orchestration.correct_text import has_text, without_block

    assert without_block("  ~~ ll ~~\n", placed("~~ ll ~~", 2, ymin=0.1)) == ""
    assert not has_text("\n\n -- \n") and has_text("a")


def test_removed_block_takes_its_heading_marks():
    from cipher.orchestration.correct_text import without_block

    text = "## Harbor sheet\n\nCrate count"
    assert without_block(text, placed("Harbor sheet", 3, ymin=0.1)) == "Crate count"
    assert without_block(text, placed("Crate count", 17, ymin=0.5)) == "## Harbor sheet"


def test_block_update_takes_a_known_label_or_a_box():
    import pytest
    from pydantic import ValidationError

    from cipher.schemas.content.text_correction import PageBlockUpdate

    assert PageBlockUpdate(label="Section-Header").box is None
    with pytest.raises(ValidationError):
        PageBlockUpdate(label="Banner")
    with pytest.raises(ValidationError):
        PageBlockUpdate()


def test_table_block_found_across_its_pipes_and_rule():
    page = "Intro.\n\n| Item | Qty |\n| --- | --- |\n| Rope | 9 |"
    (located,) = _locate_blocks([block("Item Qty\nRope 9")], page, 0)
    assert page[located.start_offset : located.end_offset] == "Item | Qty |\n| --- | --- |\n| Rope | 9"


def test_block_update_takes_text():
    from cipher.schemas.content.text_correction import PageBlockUpdate

    assert PageBlockUpdate(text="UNITED STATES").text == "UNITED STATES"
    with pytest.raises(ValueError):
        PageBlockUpdate(text="")


async def test_merged_blocks_become_one_box_in_reading_order(monkeypatch):
    from cipher.orchestration import correct_text
    from cipher.schemas.content.extraction import ExtractedText

    def block(text: str, start: int | None, xmin: float) -> PageBlock:
        box = BoundingBox(xmin=xmin, ymin=0.2, xmax=xmin + 0.1, ymax=0.3)
        end = None if start is None else start + len(text)
        return PageBlock(page=1, text=text, box=box, start_offset=start, end_offset=end)

    layout = [block("Health", 6, 0.3), block("Other", 20, 0.8), block("Wexley", 0, 0.1), block("ONE", None, 0.5)]
    text = ExtractedText.model_construct(id="t", content="Wexley Health ... Other", layout=layout)
    saved: dict = {}

    async def with_block(session, *, file_id, index):
        return text

    async def save_layout(session, *, text, blocks, corrected_by):
        saved["blocks"] = blocks

    monkeypatch.setattr(correct_text, "_text_with_block", with_block)
    monkeypatch.setattr(correct_text, "_save_layout", save_layout)
    merged = await correct_text.merge_blocks(None, file_id="f", indexes=[3, 0, 2], corrected_by="me")

    assert merged.text == "Wexley\nHealth\nONE"
    assert (merged.box.xmin, merged.box.xmax) == (0.1, 0.6)
    assert (merged.start_offset, merged.end_offset) == (0, 12)
    assert [b.text for b in saved["blocks"]] == ["Wexley\nHealth\nONE", "Other"]
