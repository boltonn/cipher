from pyocr.indra import without_echoes


def _block(text: str, xmin: float, ymin: float, xmax: float, ymax: float) -> dict:
    return {"page": 1, "label": "Text", "text": text, "box": {"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax}}


def test_letters_read_again_inside_their_word_are_dropped_with_their_text():
    word = _block("TALLOWMERE", 0.1, 0.3, 0.8, 0.6)
    echo_o = _block("O", 0.4, 0.32, 0.45, 0.6)
    echo_m = _block("M", 0.5, 0.33, 0.55, 0.58)
    markdown = "TALLOWMERE\n\nO\n\nM\n\nAND PARTNERS"
    text, blocks = without_echoes(markdown, [word, echo_o, echo_m])
    assert blocks == [word]
    assert text.split() == ["TALLOWMERE", "AND", "PARTNERS"]


def test_short_text_kept_when_the_block_around_it_does_not_say_it_or_it_stands_alone():
    listing = _block("23\n24\nQuillfeather Sticks", 0.1, 0.1, 0.9, 0.9)
    number = _block("19", 0.2, 0.2, 0.25, 0.9)
    alone = _block("A", 0.95, 0.95, 0.99, 0.99)
    text, blocks = without_echoes("23\n24\nQuillfeather Sticks\n19\nA", [listing, number, alone])
    assert blocks == [listing, number, alone]
    assert text == "23\n24\nQuillfeather Sticks\n19\nA"


def test_a_misread_letter_as_tall_as_its_line_is_dropped_but_short_real_text_is_kept():
    line = {"text": "Quillfeather", "box": {"xmin": 0.1, "ymin": 0.2, "xmax": 0.9, "ymax": 0.4}}
    word = {**_block("Quillfeather", 0.1, 0.2, 0.9, 0.4), "lines": [line]}
    misread = _block("N", 0.3, 0.21, 0.35, 0.39)
    form = _block("Check one: Yes", 0.1, 0.5, 0.9, 0.7)
    choice = _block("X No", 0.6, 0.52, 0.7, 0.68)
    _, blocks = without_echoes("", [word, misread, form, choice])
    assert blocks == [word, form, choice]


def test_two_letters_misread_inside_a_word_and_echo_lines_inside_a_block_go():
    lines = [
        {"text": "Quillfeather", "box": {"xmin": 0.1, "ymin": 0.2, "xmax": 0.9, "ymax": 0.4}},
        {"text": "h", "box": {"xmin": 0.5, "ymin": 0.21, "xmax": 0.55, "ymax": 0.39}},
    ]
    word = {**_block("Quillfeather", 0.1, 0.2, 0.9, 0.4), "lines": lines}
    misread = _block("It", 0.3, 0.22, 0.34, 0.38)
    text, blocks = without_echoes("It\n\nQuillfeather", [misread, word])
    assert [block["text"] for block in blocks] == ["Quillfeather"]
    assert [line["text"] for line in blocks[0]["lines"]] == ["Quillfeather"]
    assert text.strip() == "Quillfeather"
