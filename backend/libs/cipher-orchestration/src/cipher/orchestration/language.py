"""Language identification: which language a text is in, as an ISO 639-1 code.

fastText lid.176 by default (`LANGUAGE_DETECTOR=lingua` for lingua), kept to `LANGUAGES`: its first guess
in that set below `MIN_CONFIDENCE` is `None` (unknown), so account lists, addresses, tables and code stay
unknown instead of reading as Tagalog or Zulu. URLs, email addresses, MIME encoded words and tokens
containing digits are dropped before detection. Text with too few letters, or binary or mis-decoded text,
is `None` too.
"""

import re
import unicodedata
from collections.abc import Collection, Sequence
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from cipher.orchestration.settings import settings
from cipher.schemas.content.translation import LanguageDetector

if TYPE_CHECKING:
    from fasttext.FastText import _FastText
    from lingua import LanguageDetector as LinguaDetector

ENGLISH = "en"
MIN_LETTERS = 12
MIN_DISTINCT_WORDS = 3
MIN_CONFIDENCE = 0.5
MIN_RELATIVE_DISTANCE = 0.1
FASTTEXT_TOP_K = 30
# The languages a text can be labelled with (lingua's set): a model's guess outside it is passed over.
_NAMES = (
    "af Afrikaans|ar Arabic|az Azerbaijani|be Belarusian|bg Bulgarian|bn Bengali|bs Bosnian|ca Catalan|"
    "cs Czech|cy Welsh|da Danish|de German|el Greek|en English|eo Esperanto|es Spanish|et Estonian|"
    "eu Basque|fa Persian|fi Finnish|fr French|ga Irish|gu Gujarati|he Hebrew|hi Hindi|hr Croatian|"
    "hu Hungarian|hy Armenian|id Indonesian|is Icelandic|it Italian|ja Japanese|ka Georgian|kk Kazakh|"
    "ko Korean|la Latin|lg Ganda|lt Lithuanian|lv Latvian|mi Maori|mk Macedonian|mn Mongolian|mr Marathi|"
    "ms Malay|nb Norwegian Bokmal|nl Dutch|nn Norwegian Nynorsk|pa Punjabi|pl Polish|pt Portuguese|"
    "ro Romanian|ru Russian|sk Slovak|sl Slovene|sn Shona|so Somali|sq Albanian|sr Serbian|st Sotho|"
    "sv Swedish|sw Swahili|ta Tamil|te Telugu|th Thai|tl Tagalog|tn Tswana|tr Turkish|ts Tsonga|"
    "uk Ukrainian|ur Urdu|vi Vietnamese|xh Xhosa|yo Yoruba|zh Chinese|zu Zulu"
)
LANGUAGE_NAMES = {code: name for code, name in (entry.split(" ", 1) for entry in _NAMES.split("|"))}
# lid.176 labels for the same language under another code.
_FASTTEXT_ALIASES = {"no": "nb", "sh": "sr", "iw": "he"}

_NOISE = re.compile(
    r"<[^>]{0,200}>|https?://\S+|www\.\S+|\S+@\S+|\S+ (?:at|на|ПРИ) \S+\.\w+|=\?[^?\s]+\?[bqBQ]\?[^?\s]*\?=|[^\s⺀-鿿가-힯]*\d[^\s⺀-鿿가-힯]*",
)


# Hangul fillers and other "letters" that render as nothing: marketing preheaders pad with them.
_INVISIBLE = re.compile("[\u115f\u1160\u3164\uffa0\u034f\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")
# The commonest small words of Latin-script languages, to tell prose from name lists, tables and code
# that n-grams call Tagalog, Latin or Welsh. Languages missing here are never read as prose.
_FUNCTION_WORDS = {
    "fr": "le la les de des du un une et ou à au aux en dans pour par sur avec que qui ne pas vous nous est son ses votre vos ce cette",
    "es": "el la los las de del un una y o en para por con que se no su sus es al lo como más le usted",
    "de": "der die das den dem des ein eine und oder in im zu mit von für auf ist nicht sie wir ihr ihre bei an sich",
    "it": "il lo la i gli le di del della un una e o in per con che non si è al da su sono",
    "pt": "o a os as de do da dos das um uma e ou em no na para por com que não se é ao seu sua",
    "nl": "de het een en of in op met voor van te is niet dat die zijn u uw je bij aan",
}
MIN_FUNCTION_WORD_SHARE = 0.15
MIN_READABLE_SHARE = 0.6
_ACRONYM = re.compile(r"\b[A-Z][A-Z/]+s?\b")
_LATIN_WORD = re.compile(r"\b[A-Za-z][A-Za-z'-]*\b")
_TABLE_MARKS = frozenset("|-:.,;%()/+")


def _is_letter(character: str) -> bool:
    """Letters and the vowel signs and accents written on them (Devanagari, Thai, Arabic harakat)."""
    return character.isalpha() or unicodedata.category(character).startswith("M")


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
    return sum(_is_letter(character) for character in text)


@cache
def _lingua(languages: frozenset[str] | None = None) -> "LinguaDetector":
    try:
        from lingua import IsoCode639_1, Language, LanguageDetectorBuilder
    except ImportError as exc:
        raise RuntimeError(
            "LANGUAGE_DETECTOR=lingua needs lingua: `uv sync --extra language-detection-lingua` in "
            "libs/cipher-orchestration"
        ) from exc
    if languages:
        chosen = [Language.from_iso_code_639_1(getattr(IsoCode639_1, code.upper())) for code in sorted(languages)]
        builder = LanguageDetectorBuilder.from_languages(*chosen)
    else:
        builder = LanguageDetectorBuilder.from_all_languages()
    return builder.with_minimum_relative_distance(MIN_RELATIVE_DISTANCE).with_preloaded_language_models().build()


@cache
def _fasttext(model_path: Path | None) -> "_FastText":
    try:
        import fasttext
    except ImportError as exc:
        raise RuntimeError(
            "Language detection needs fastText: `uv sync --extra language-detection` in libs/cipher-orchestration"
        ) from exc
    path = model_path.expanduser() if model_path else None
    if path is None or not path.is_file():
        raise RuntimeError(
            f"No fastText language model{f' at {path}' if path else ''}: set MODEL_DIR and run "
            "`cipher download-models`, or set LANGUAGE_MODEL_PATH"
        )
    vars(fasttext.FastText)["eprint"] = lambda *_: None
    return fasttext.load_model(str(path))


def _detect_lingua(texts: list[str], languages: frozenset[str] | None) -> list[str | None]:
    results = _lingua(languages).detect_languages_in_parallel_of(texts)
    return [result.iso_code_639_1.name.lower() if result else None for result in results]


def _fasttext_code(label: str) -> str:
    code = label.removeprefix("__label__")
    return _FASTTEXT_ALIASES.get(code, code)


def _detect_fasttext(texts: list[str], languages: frozenset[str], model_path: Path | None) -> list[str | None]:
    lines = [" ".join(text.split()) for text in texts]
    all_labels, all_scores = _fasttext(model_path).f.multilinePredict(lines, FASTTEXT_TOP_K, 0.0, "strict")
    detected = []
    for labels, scores in zip(all_labels, all_scores, strict=True):
        guesses = [(_fasttext_code(label), float(score)) for label, score in zip(labels, scores, strict=True)]
        code, score = next(((code, score) for code, score in guesses if code in languages), (None, 0.0))
        detected.append(code if score >= MIN_CONFIDENCE else None)
    return detected


def _is_readable(text: str) -> bool:
    """False for binary or mis-decoded text: too few letters, or Latin letters mostly accented symbols.

    Digits and table rules don't count against the letters, so a table of Arabic names and numbers is readable.
    """
    visible = [
        character for character in text if not (character.isspace() or character.isdigit() or character in _TABLE_MARKS)
    ]
    letters = [character for character in visible if _is_letter(character)]
    if len(letters) < MIN_READABLE_SHARE * len(visible):
        return False
    latin = [character for character in letters if _is_latin(character)]
    if len(latin) >= 20 and sum(not character.isascii() for character in latin) >= 0.3 * len(latin):
        return False
    han = [character for character in letters if "\u3400" <= character <= "\u9fff"]
    return len(han) < 20 or sum(map(_is_two_ascii_bytes, han)) < 0.8 * len(han)


def _is_detectable(text: str) -> bool:
    """Enough readable letters, and Latin-script text with a few different words (`left left left` is not Polish)."""
    if _letters(text) < MIN_LETTERS or not _is_readable(text):
        return False
    if non_latin_letters(text) > sum(map(_is_latin, text)):
        return True
    return len(set(re.findall(r"[^\W\d_]+", text.lower()))) >= MIN_DISTINCT_WORDS


def _is_two_ascii_bytes(character: str) -> bool:
    """ASCII text decoded as UTF-16 turns each pair of letters into one CJK character."""
    code = ord(character)
    return 0x20 <= code >> 8 < 0x7F and 0x20 <= code & 0xFF < 0x7F


def reads_as_prose(text: str, language: str) -> bool:
    """Whether `text` is running text in `language`, not a list or code that merely scores as it.

    Another script than Latin always counts; a Latin-script language needs its common small words.
    """
    cleaned = detectable_text(text)
    if non_latin_letters(cleaned) > sum(map(_is_latin, cleaned)):
        return True
    words = re.findall(r"\w+", cleaned.lower())
    common = frozenset(_FUNCTION_WORDS.get(language, "").split())
    return bool(words) and sum(word in common for word in words) / len(words) >= MIN_FUNCTION_WORD_SHARE


def detect_languages(
    texts: Sequence[str],
    *,
    candidates: Collection[str] | None = None,
    detector: LanguageDetector | None = None,
) -> list[str | None]:
    """The language of each text (ISO 639-1, lowercase), `None` when unknown.

    Args:
        texts: Texts to identify.
        candidates: Restrict the choice to these languages plus English (e.g. a file's languages, for short labels).
        detector: Model to use; `LANGUAGE_DETECTOR` (fastText by default) when not given.
    """
    chosen = frozenset({ENGLISH, *(code.lower() for code in candidates)}) if candidates else None
    chosen = chosen if chosen and len(chosen) > 1 else None
    cleaned = [detectable_text(text) for text in texts]
    if (detector or settings.language_detector) == LanguageDetector.LINGUA:
        detected = _detect_lingua(cleaned, chosen)
    else:
        detected = _detect_fasttext(cleaned, chosen or frozenset(LANGUAGE_NAMES), settings.language_model_path)
    return [
        language if language and _is_detectable(text) else None
        for text, language in zip(cleaned, detected, strict=True)
    ]


def detect_language(
    text: str, *, candidates: Collection[str] | None = None, detector: LanguageDetector | None = None
) -> str | None:
    """The language of one text (ISO 639-1, lowercase), `None` when unknown."""
    return detect_languages([text], candidates=candidates, detector=detector)[0]


def language_name(code: str | None) -> str | None:
    """English name of an ISO 639-1 code (`ru` -> `Russian`), for prompts; None when unknown."""
    return LANGUAGE_NAMES.get(code.lower()) if code else None


def needs_translation(text: str, language: str | None, *, target_language: str = ENGLISH) -> bool:
    """True for text in a known language other than the target, or unknown text with letters in another script."""
    if language is not None:
        return language != target_language
    return target_language == ENGLISH and non_latin_letters(text) >= 3
