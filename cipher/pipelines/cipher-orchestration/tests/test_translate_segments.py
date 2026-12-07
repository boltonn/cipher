from cipher.orchestration.translate import MAX_SEGMENT_CHARS, assemble, segment_text
from cipher.schemas.content.translation import TranslatedSegment, Translation


def test_paragraphs_become_segments_with_offsets():
    text = "  Заголовок\n\nПервый абзац.\nВторая строка.\n\n\n| a | b |\n|---|---|"
    segments = segment_text(text)
    assert [s.text for s in segments] == ["Заголовок", "Первый абзац.\nВторая строка.", "| a | b |\n|---|---|"]
    assert all(text[s.start : s.end] == s.text for s in segments)


def test_window_keeps_whole_paragraphs_it_touches():
    text = "один\n\nдва три\n\nчетыре"
    assert [s.text for s in segment_text(text, start=text.index("три"), end=text.index("три") + 1)] == ["два три"]


def test_long_paragraph_is_split_under_the_limit():
    sentence = "Это довольно длинное предложение о системе. "
    text = sentence * (2 * MAX_SEGMENT_CHARS // len(sentence) + 3)
    segments = segment_text(text)
    assert len(segments) >= 3 and all(len(s.text) <= MAX_SEGMENT_CHARS for s in segments)
    assert all(text[s.start : s.end] == s.text for s in segments)


def test_assemble_swaps_translated_segments_only():
    text = "Привет\n\nHello\n\nПока"
    segments = segment_text(text)
    done = [
        TranslatedSegment(
            start_offset=s.start,
            end_offset=s.end,
            text=s.text,
            translation=None if s.text == "Hello" else Translation(id="x", text_translated=s.text.upper(), model="m"),
        )
        for s in segments
    ]
    assert assemble(text, done) == "ПРИВЕТ\n\nHello\n\nПОКА"
