"""Language identification with lingua: which language a text is in, as an ISO 639-1 code.

URLs, email addresses, MIME encoded words and tokens containing digits are dropped before
detection -- they read as German or Latin to a character n-gram model. Text with too few letters
left, binary or mis-decoded text, or no clear winner, is `None` (unknown) rather than a guess. Latin text
with a normal share of English function words is English whatever the n-grams say (name lists,
sports results and email headers otherwise read as Tagalog or Latin).
"""

import re
from collections.abc import Collection, Sequence
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lingua import LanguageDetector

ENGLISH = "en"
MIN_LETTERS = 12
MIN_RELATIVE_DISTANCE = 0.1

_NOISE = re.compile(
    r"<[^>]{0,200}>|https?://\S+|www\.\S+|\S+@\S+|\S+ (?:at|на|ПРИ) \S+\.\w+|=\?[^?\s]+\?[bqBQ]\?[^?\s]*\?=|\S*\d\S*",
)


# Hangul fillers and other "letters" that render as nothing: marketing preheaders pad with them.
_INVISIBLE = re.compile("[\u115f\u1160\u3164\uffa0\u034f\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")
_ENGLISH_WORDS = frozenset(
    [
        "the",
        "and",
        "of",
        "to",
        "in",
        "for",
        "is",
        "on",
        "with",
        "you",
        "your",
        "this",
        "that",
        "are",
        "be",
        "at",
        "from",
        "by",
        "it",
        "as",
        "we",
        "our",
        "or",
        "have",
        "will",
        "not",
        "can",
        "an",
        "all",
        "more",
        "if",
        "was",
        "has",
        "new",
        "get",
        "here",
        "now",
    ]
)
MIN_ENGLISH_WORD_SHARE = 0.08
MIN_READABLE_SHARE = 0.6
_ACRONYM = re.compile(r"\b[A-Z][A-Z/]+s?\b")
_LATIN_WORD = re.compile(r"\b[A-Za-z][A-Za-z'-]*\b")


def _is_latin(character: str) -> bool:
    return character.isalpha() and ord(character) < 0x250


def non_latin_letters(text: str) -> int:
    """Letters outside the Latin script (Cyrillic, Arabic, CJK...)."""
    return sum(character.isalpha() and not _is_latin(character) for character in text)


def detectable_text(text: str) -> str:
    """`text` reduced to what carries its language.

    Drops URLs, addresses, encoded words, codes with digits and acronyms; when most letters are in
    another script, Latin words too (`Протоколы ... AppleTalk Transaction Protocol` is Russian).
    """
    text = _ACRONYM.sub(" ", _NOISE.sub(" ", _INVISIBLE.sub("", text)))
    if non_latin_letters(text) > sum(map(_is_latin, text)):
        text = _LATIN_WORD.sub(" ", text)
    return text


def _letters(text: str) -> int:
    return sum(character.isalpha() for character in text)


@cache
def _detector(languages: frozenset[str] | None = None) -> "LanguageDetector":
    try:
        from lingua import IsoCode639_1, Language, LanguageDetectorBuilder
    except ImportError as exc:
        raise RuntimeError(
            "Language detection needs lingua: `uv sync --extra language-detection` in pipelines/cipher-orchestration"
        ) from exc
    if languages:
        chosen = [Language.from_iso_code_639_1(getattr(IsoCode639_1, code.upper())) for code in sorted(languages)]
        builder = LanguageDetectorBuilder.from_languages(*chosen)
    else:
        builder = LanguageDetectorBuilder.from_all_languages()
    return builder.with_minimum_relative_distance(MIN_RELATIVE_DISTANCE).with_preloaded_language_models().build()


def _is_readable(text: str) -> bool:
    """False for binary or mis-decoded text: too few letters, or Latin letters mostly accented symbols."""
    visible = [character for character in text if not character.isspace()]
    letters = [character for character in visible if character.isalpha()]
    if len(letters) < MIN_READABLE_SHARE * len(visible):
        return False
    latin = [character for character in letters if _is_latin(character)]
    if len(latin) >= 20 and sum(not character.isascii() for character in latin) >= 0.3 * len(latin):
        return False
    han = [character for character in letters if "\u3400" <= character <= "\u9fff"]
    return len(han) < 20 or sum(map(_is_two_ascii_bytes, han)) < 0.8 * len(han)


def _is_two_ascii_bytes(character: str) -> bool:
    """ASCII text decoded as UTF-16 turns each pair of letters into one CJK character."""
    code = ord(character)
    return 0x20 <= code >> 8 < 0x7F and 0x20 <= code & 0xFF < 0x7F


def _english_word_share(text: str) -> float:
    words = _LATIN_WORD.findall(text.lower())
    return sum(word in _ENGLISH_WORDS for word in words) / len(words) if words else 0.0


def _label(text: str, result) -> str | None:  # noqa: ANN001 -- lingua.Language | None
    if result is None or _letters(text) < MIN_LETTERS or not _is_readable(text):
        return None
    language = result.iso_code_639_1.name.lower()
    if language != ENGLISH and _english_word_share(text) >= MIN_ENGLISH_WORD_SHARE:
        return ENGLISH
    return language


def detect_languages(texts: Sequence[str], *, candidates: Collection[str] | None = None) -> list[str | None]:
    """The language of each text (ISO 639-1, lowercase), `None` when unknown.

    Args:
        texts: Texts to identify, detected in parallel.
        candidates: Restrict the choice to these languages plus English (e.g. a file's languages, for short labels).
    """
    languages = frozenset({ENGLISH, *(code.lower() for code in candidates)}) if candidates else None
    detector = _detector(languages if languages and len(languages) > 1 else None)
    cleaned = [detectable_text(text) for text in texts]
    results = detector.detect_languages_in_parallel_of(cleaned)
    return [_label(text, result) for text, result in zip(cleaned, results, strict=True)]


def detect_language(text: str, *, candidates: Collection[str] | None = None) -> str | None:
    """The language of one text (ISO 639-1, lowercase), `None` when unknown."""
    return detect_languages([text], candidates=candidates)[0]


@cache
def language_name(code: str | None) -> str | None:
    """English name of an ISO 639-1 code (`ru` -> `Russian`), for prompts; None when unknown."""
    if not code:
        return None
    from lingua import IsoCode639_1, Language

    try:
        return Language.from_iso_code_639_1(getattr(IsoCode639_1, code.upper())).name.title()
    except (AttributeError, ValueError):
        return None


def needs_translation(text: str, language: str | None, *, target_language: str = ENGLISH) -> bool:
    """True for text in a known language other than the target, or unknown text with letters in another script."""
    if language is not None:
        return language != target_language
    return target_language == ENGLISH and non_latin_letters(text) >= 3
