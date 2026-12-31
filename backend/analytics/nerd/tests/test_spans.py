"""Span merging: BIO tags to name spans, with the boundaries a name never has trimmed off."""

from nerd.model import NerdModel, _mask


def test_list_counter_is_not_part_of_the_name():
    """`Greg Wexley(2)`: the `(2` a list or footnote glues on stays out of the span."""
    text = "Greg Wexley(2)/Zoe Wexley(3)"
    offsets = [(0, 4), (5, 11), (11, 12), (12, 13), (13, 14), (14, 15), (15, 18), (19, 25), (25, 26), (26, 27)]
    tags = ["B-person", "I-person", "I-person", "I-person", "O", "O", "B-person", "I-person", "I-person", "I-person"]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), text, offsets, tags, [0.9] * len(tags))
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley", "Zoe Wexley"]


def test_file_extension_is_not_part_of_the_name():
    """`<Interview Itinerary - Greg Wexley.doc>`: the attachment's extension stays out of the span."""
    text = "Itinerary - Greg Wexley.doc>"
    offsets = [(0, 9), (10, 11), (12, 16), (17, 23), (23, 24), (24, 27), (27, 28)]
    tags = ["O", "O", "B-person.name", "I-person.name", "I-person.name", "I-person.name", "O"]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), text, offsets, tags, [0.9] * len(tags))
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley"]


def test_a_column_gap_ends_a_name_but_not_an_address():
    """`WEXLEY, GREG      ZOE WEXLEY`: two people in a column layout, not one name."""
    text = "WEXLEY, GREG      ZOE WEXLEY"
    offsets = [(0, 6), (6, 7), (8, 12), (18, 21), (22, 28)]
    tags = ["B-person.name", "I-person.name", "I-person.name", "I-person.name", "I-person.name"]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), text, offsets, tags, [0.9] * len(tags))
    assert [text[s:e] for s, e, _, _ in spans] == ["WEXLEY, GREG", "ZOE WEXLEY"]
    address = "12 Elm St\tDenver, CO   80202"
    offsets = [(0, 2), (3, 6), (7, 9), (10, 16), (16, 17), (18, 20), (23, 28)]
    tags = ["B-location.address", *["I-location.address"] * 6]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), address, offsets, tags, [0.9] * len(tags))
    assert [address[s:e] for s, e, _, _ in spans] == [address]


def test_addresses_and_urls_are_blanked_in_place():
    text = "Greg Wexley gwexley04@gmail.com http://www.wexley.example"
    masked = _mask(text)
    assert len(masked) == len(text)
    assert masked.rstrip() == "Greg Wexley"


def test_quotes_around_a_name_are_blanked_but_not_inside_a_word():
    """`'Greg Wexley'` lost its first name (the word started with the quote); `O'Wexley's` keeps both."""
    text = "Cc: 'Greg Wexley'; \"Zoe O'Wexley's\" and \u2018Dana Quillfield\u2019"
    masked = _mask(text)
    assert len(masked) == len(text)
    assert masked == "Cc:  Greg Wexley ;  Zoe O'Wexley's  and  Dana Quillfield "


def test_glued_leading_punctuation_does_not_tag_the_word():
    """`(Greg Wexley)` lost its first name: the word took the O of its `(` piece, not the B- of `Greg`."""
    text = "a pilot (Greg Wexley) and [Zoe Wexley]"
    offsets = [(0, 1), (2, 7), (8, 9), (9, 13), (14, 20), (20, 21), (22, 25), (26, 27), (27, 30), (31, 37), (37, 38)]
    word_ids = [0, 1, 2, 2, 3, 3, 4, 5, 5, 6, 6]
    tags = ["O", "O", "O", "B-person", "I-person", "O", "O", "O", "B-person", "I-person", "O"]
    model = NerdModel.__new__(NerdModel)
    offs, word_tags, scores = NerdModel._pool_words(text, offsets, tags, [0.9] * len(tags), word_ids)
    spans = model._merge(text, offs, word_tags, scores)
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley", "Zoe Wexley"]


def test_scripts_without_spaces_are_not_pooled_into_one_word():
    """`格雷格在上海 Wexley`: the tokenizer calls a whole Chinese run one word; a spaced name is still pooled whole."""
    text = "格雷格在上海 Wexley"
    offsets = [(0, 1), (1, 3), (3, 4), (4, 6), (7, 10), (10, 13)]
    word_ids = [0, 0, 0, 0, 1, 1]
    tags = ["B-person", "I-person", "O", "B-location", "B-person", "O"]
    model = NerdModel.__new__(NerdModel)
    offs, word_tags, scores = NerdModel._pool_words(text, offsets, tags, [0.9] * len(tags), word_ids)
    spans = model._merge(text, offs, word_tags, scores)
    assert [text[s:e] for s, e, _, _ in spans] == ["格雷格", "上海", "Wexley"]


def test_a_slash_ends_a_word():
    """`Greg Wexley/HOU/ECT@ECT`: the mail routing after the name keeps its own tags."""
    text = "Greg Wexley/HOU/ECT@ECT"
    offsets = [(0, 4), (5, 8), (8, 11), (11, 12), (12, 15), (15, 16), (16, 23)]
    word_ids = [0, 1, 1, 1, 1, 1, 1]
    tags = ["B-person", "I-person", "O", "O", "O", "O", "O"]
    model = NerdModel.__new__(NerdModel)
    offs, word_tags, scores = NerdModel._pool_words(text, offsets, tags, [0.9] * len(tags), word_ids)
    spans = model._merge(text, offs, word_tags, scores)
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley"]


def test_a_slash_after_one_letter_stays_in_the_name():
    """`r/science` is one name, not `r` and `science`."""
    text = "r/science"
    model = NerdModel.__new__(NerdModel)
    offs, tags, scores = NerdModel._pool_words(
        text, [(0, 1), (1, 2), (2, 9)], ["B-organization", "O", "O"], [0.9] * 3, [0, 0, 0]
    )
    assert [text[s:e] for s, e, _, _ in model._merge(text, offs, tags, scores)] == [text]
