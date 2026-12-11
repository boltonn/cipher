"""What the `translate` pack sends and checks: protected spans as placeholders, and the per-segment checks.

Protected spans (URLs, addresses, phone numbers, codes -- found by the caller, e.g. with
pyselectors) are swapped for `<xN/>` placeholders before the model sees the text and put
back after, so an identifier is never re-typed by the model. Every output is checked for its
placeholders, `<sN>` formatting tags, table rows and length; the language check needs a
language detector, so the caller runs it.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from cipher.schemas.content.translation import TranslationIssue

PLACEHOLDER = re.compile(r"<x(\d+)\s*/>")
FORMAT_TAG = re.compile(r"</?s\d+>")
TABLE_ROW = re.compile(r"^\s*\|", re.MULTILINE)
MIN_CHARS_FOR_LENGTH_CHECK = 80
LENGTH_RATIO_BAND = (0.45, 2.6)
_COMMENTARY = re.compile(r"^(here is|here's|translation:|sure[,!])", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProtectedText:
    """Source text with protected spans swapped for placeholders, and the originals to restore."""

    text: str
    originals: dict[int, str] = field(default_factory=dict)

    def restore(self, translated: str) -> str:
        """Put each placeholder's original back (unknown placeholders are left as written)."""
        return PLACEHOLDER.sub(lambda match: self.originals.get(int(match.group(1)), match.group(0)), translated)


def protect(text: str, spans: Sequence[tuple[int, int]]) -> ProtectedText:
    """Replace `spans` (start, end; non-overlapping) of `text` with `<x1/>`, `<x2/>`, ..."""
    parts, originals, cursor = [], {}, 0
    for number, (start, end) in enumerate(sorted(spans), start=1):
        if start < cursor or end <= start:
            continue
        parts.append(text[cursor:start])
        parts.append(f"<x{number}/>")
        originals[number] = text[start:end]
        cursor = end
    parts.append(text[cursor:])
    return ProtectedText(text="".join(parts), originals=originals)


def check(source: ProtectedText, translated: str) -> list[TranslationIssue]:
    """Issues of a raw model output (placeholders not yet restored) against its protected source."""
    issues: list[TranslationIssue] = []
    if Counter(PLACEHOLDER.findall(translated)) != Counter(str(number) for number in source.originals):
        issues.append(TranslationIssue.IDENTIFIER_CHANGED)
    if sorted(FORMAT_TAG.findall(translated)) != sorted(FORMAT_TAG.findall(source.text)) or len(
        TABLE_ROW.findall(translated)
    ) != len(TABLE_ROW.findall(source.text)):
        issues.append(TranslationIssue.FORMATTING_LOST)
    if len(source.text) >= MIN_CHARS_FOR_LENGTH_CHECK:
        ratio = len(translated) / len(source.text)
        if ratio < LENGTH_RATIO_BAND[0]:
            issues.append(TranslationIssue.TOO_SHORT)
        elif ratio > LENGTH_RATIO_BAND[1] or (_COMMENTARY.match(translated) and not _COMMENTARY.match(source.text)):
            issues.append(TranslationIssue.TOO_LONG)
    return issues


def strip_format_tags(text: str) -> str:
    """Drop `<sN>` tags, for a segment whose formatting could not be kept."""
    return FORMAT_TAG.sub("", text)
