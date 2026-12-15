"""Ambiguous names: a one-word name two or more of the suggested people could be."""

from cipher.orchestration.ambiguous_names import _is_ambiguous


def test_shared_surname_is_ambiguous():
    """`Wexley` fits Greg and Tom Wexley; `Greg` only one of them; a handle is never a name."""
    assert _is_ambiguous("wexley", ["Greg Wexley", "Tom Wexley"])
    assert not _is_ambiguous("greg", ["Greg Wexley", "Tom Wexley"])
    assert not _is_ambiguous("wexley04", ["Greg Wexley", "Tom Wexley"])
    assert not _is_ambiguous("wexley", ["Greg Wexley"])
