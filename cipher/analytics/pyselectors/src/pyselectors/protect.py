"""Spans a translation must copy through character for character.

Every selector (emails, phones, IPs, IBANs, crypto addresses, handles ...) plus what is not a
selector but still must not be re-typed: URLs, hashes and code-like tokens that mix letters and
digits (`x86_64`, `6a39ae78`, `ISO-9001`). A model asked to translate text around them can drop
or "correct" a character; the translator swaps these spans for placeholders instead.
"""

import re

from pyselectors.extract import extract_selectors

_URL = re.compile(r"(?:https?|ftp)://[^\s<>\"'`]+|\bwww\.[^\s<>\"'`]+", re.IGNORECASE)
_HEX = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b", re.IGNORECASE)
_CODE = re.compile(r"\b(?=[A-Za-z0-9_./-]*\d)(?=[A-Za-z0-9_./-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_./-]{4,}[A-Za-z0-9]\b")
_TRAILING = ".,;:!?)]}»"


def _trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    while end > start and text[end - 1] in _TRAILING:
        end -= 1
    return start, end


def protected_spans(text: str, *, language: str | None = None) -> list[tuple[int, int]]:
    """Non-overlapping (start, end) spans of `text` to keep verbatim when translating, in order.

    Args:
        text: The text about to be translated.
        language: ISO 639-1 hint for the selector context lexicons.
    """
    spans = [(span.start_offset, span.end_offset) for span in extract_selectors(text, language=language)]
    spans += [_trimmed(text, *match.span()) for match in _URL.finditer(text)]
    spans += [match.span() for pattern in (_HEX, _CODE) for match in pattern.finditer(text)]
    merged: list[tuple[int, int]] = []
    for start, end in sorted(span for span in spans if span[1] > span[0]):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged
