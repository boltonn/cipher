"""Span merging: BIO tags to name spans, with the boundaries a name never has trimmed off."""

from nerd.model import NerdModel, _mask_urls


def test_list_counter_is_not_part_of_the_name():
    """`Greg Wexley(2)`: the `(2` a list or footnote glues on stays out of the span."""
    text = "Greg Wexley(2)/Zoe Wexley(3)"
    offsets = [(0, 4), (5, 11), (11, 12), (12, 13), (13, 14), (14, 15), (15, 18), (19, 25), (25, 26), (26, 27)]
    tags = ["B-person", "I-person", "I-person", "I-person", "O", "O", "B-person", "I-person", "I-person", "I-person"]
    spans = NerdModel._merge(NerdModel.__new__(NerdModel), text, offsets, tags, [0.9] * len(tags))
    assert [text[s:e] for s, e, _, _ in spans] == ["Greg Wexley", "Zoe Wexley"]


def test_addresses_and_urls_are_blanked_in_place():
    text = "Greg Wexley gwexley04@gmail.com http://www.wexley.example"
    masked = _mask_urls(text)
    assert len(masked) == len(text)
    assert masked.rstrip() == "Greg Wexley"
