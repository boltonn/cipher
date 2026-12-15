"""Span merging: BIO tags to name spans, with the boundaries a name never has trimmed off."""

from nerd.model import NerdModel, _mask


def test_list_counter_is_not_part_of_the_name():
    """`Greg Wexley(2)`: the `(2` a list or footnote glues on stays out of the span."""
    text = "Greg Wexley(2)/Zoe Wexley(3)"
    offsets = [(0, 4), (5, 11), (11, 12), (12, 13), (13, 14), (14, 15), (15, 18), (19, 25), (25, 26), (26, 27)]
    tags = ["B-person", "I-person", "I-person", "I-person", "O", "O", "B-person", "I-person", "I-person", "I-person"]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), text, offsets, tags, [0.9] * len(tags))
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley", "Zoe Wexley"]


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
