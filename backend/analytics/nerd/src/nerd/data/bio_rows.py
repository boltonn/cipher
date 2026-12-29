"""Labelled text -> word/BIO rows for the training repo (`~/nerd`, `<corpus>-<lang>/{train,val}.parquet`).

Words are whitespace runs with leading and trailing punctuation split off (`(`, `Greg`, `)`), like the
other corpora; Chinese is one row word per character, the training repo's convention. Long texts become rows of at most `max_words`,
cut at the strongest break near the limit (paragraph, then line) and never inside a span.
"""

import hashlib
import re
from collections.abc import Iterator, Sequence

from nerd.data.pii_swap import Span

_WORD = re.compile(r"\S+")
_DOTTED = re.compile(r"(?:[^\W\d_]\.){2,}")  # `U.S.`, `D.C.`: the last dot belongs to the word


def _split_edges(start: int, word: str) -> list[tuple[int, int]]:
    """`(Greg` -> `(`, `Greg`: leading and trailing punctuation as their own words, as the other corpora have it.

    The training repo labels only a word's first sub-token, so a glued `(` would carry the name's tag.
    """
    alnum = [i for i, ch in enumerate(word) if ch.isalnum()]
    if not alnum:
        return [(start, start + len(word))]
    first, last = alnum[0], alnum[-1] + 1
    if dotted := _DOTTED.fullmatch(word, first, min(last + 1, len(word))):
        last = dotted.end()
    edges = [(0, first), (first, last), (last, len(word))]
    return [(start + a, start + b) for a, b in edges if b > a]


def words_with_tags(text: str, spans: Sequence[Span], *, per_char: bool = False) -> list[tuple[str, str, str]]:
    """`(word, tag, gap before it)` for every word; a word takes the tag of the span it overlaps."""
    pieces = (
        [(m.start(), m.end()) for m in re.finditer(r"\S", text)]
        if per_char
        else [piece for m in _WORD.finditer(text) for piece in _split_edges(m.start(), m.group())]
    )
    ordered = sorted(spans, key=lambda s: s.start)
    out: list[tuple[str, str, str]] = []
    index, prev_end, current = 0, 0, None
    for start, end in pieces:
        while index < len(ordered) and ordered[index].end <= start:
            index += 1
        span = ordered[index] if index < len(ordered) and ordered[index].start < end else None
        tag = "O" if span is None else f"{'I' if span is current else 'B'}-{span.label}"
        current = span
        out.append((text[start:end], tag, text[prev_end:start]))
        prev_end = end
    return out


def rows(words: list[tuple[str, str, str]], *, max_words: int) -> Iterator[tuple[list[str], list[str]]]:
    """Rows of at most `max_words`, cut at a paragraph or line break when one is near, never before an `I-` word."""
    start = 0
    while start < len(words):
        end = min(start + max_words, len(words))
        if end < len(words):
            candidates = range(end, start + max_words // 2, -1)
            end = next((i for i in candidates if "\n\n" in words[i][2] and words[i][1][0] != "I"), None) or next(
                (i for i in candidates if "\n" in words[i][2] and words[i][1][0] != "I"), None
            ) or next((i for i in candidates if words[i][1][0] != "I"), end)
        chunk = words[start:end]
        yield [w for w, _, _ in chunk], [t for _, t, _ in chunk]
        start = end


def split_of(doc_id: str, *, val_share: float = 0.05) -> str:
    """`val` for a stable `val_share` of source texts, else `train`.

    Chunks and translations (`<text id>:<chunk>`, `<text id>:<lang>:<chunk>`) share their source text's split, so no
    copy of a validation text is trained on.
    """
    source_id = doc_id.split(":", 1)[0]
    bucket = int(hashlib.md5(source_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "val" if bucket < val_share else "train"
