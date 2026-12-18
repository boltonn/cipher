"""When two names are one entity without anyone checking: the merge rules.

Pure name logic. The caller says whether the names are a person's and whether other evidence agrees
(an address, selector, attribute or face); `merge_rule` says which rule makes the pair the same, or
None. Each rule is one an analyst would accept on sight, and is recorded on the merge so an unmerge
can be counted against it.
"""

import re
import unicodedata
from collections import Counter

from cipher.names.compare import Level, compare_names
from cipher.names.nicknames import share_nickname_root
from cipher.names.normalize import fold, strip_copy_marker, tokens
from cipher.names.parse import GENERATIONAL_SUFFIXES, ParsedName, parse_name
from cipher.names.translit import to_latin

# More than one actor (`Wexley, Greg; Wexley, Zoe`) or a file name (`Greg Wexley.doc`).
_NOT_ONE_NAME = re.compile(r";|\s&\s|\sand\s|\.(?:docx?|pdf|xlsx?|txt|jpe?g|png)$", re.IGNORECASE)
_APOSTROPHES = str.maketrans("", "", "'’`")


def merge_rule(name: str, other: str, *, is_person: bool, evidence: bool) -> str | None:
    """Why two names are one entity without review, else None.

    - the same words, only case, punctuation, apostrophes, accents or a credential differ
      (`Greg T. Wexley` / `Greg T Wexley`, `Greg Wexley PhD` / `Greg Wexley`);
    - the same words with the order stated by a comma (`Wexley, Greg` / `Greg Wexley`);
    - a person's same given name and surname with middle names that agree (`Greg CF Wexley` /
      `Greg C. Wexley`);
    - a person, when other ``evidence`` agrees too: the same words in another order (`Wexley Greg` /
      `Greg C. Wexley`), a middle name on one side only, a nickname (`Wexley, Greg` / `Gregory Wexley`),
      a given name cut short with a period (`Bartholom. Wexley`), initials that agree with the full name
      (`G T Wexley CPCU` / `Greg T Wexley`), or a handle spelling the name (`gregwexley`, `gwexley`).

    Never: words joined or split differently (`Depart ment`), misspellings, look-alike letters, other
    one-word names, a lone initial for the whole given part (`G. Wexley`), different generational
    suffixes (`V`, `Jr`), a string naming several people or a file.
    """
    if any(_NOT_ONE_NAME.search(n) or mixes_scripts(n) for n in (name, other)):
        return None
    words, other_words = _merge_words(name), _merge_words(other)
    if is_person and min(len(words), len(other_words)) == 1:
        return "handle spells the full name; other evidence agrees" if evidence and handle_spells(name, other) else None
    if min(len(words), len(other_words)) < 2:
        return None
    if words == other_words:
        return "same name"
    if sorted(words) == sorted(other_words) and ("," in name) != ("," in other):
        return "same name, surname first"
    if not is_person:
        return None
    a, b = strip_copy_marker(name), strip_copy_marker(other)
    pa, pb = parse_name(a), parse_name(b)
    if _generation(pa) != _generation(pb):
        return None
    if _same_words_plus_initials(words, other_words):
        return "same name, other order; other evidence agrees" if evidence else None
    parts = compare_names(a, b).components
    if parts.get("surname") != "exact" or parts.get("middle") == "differ":
        return None
    if _core(pa) == _core(pb):
        return "same name"  # only a credential differs
    given = parts.get("given")
    if given == "exact" and pa.middle and pb.middle:
        return "same name, middle names agree"
    if not evidence:
        return None
    if given == "exact" and bool(pa.middle) != bool(pb.middle):
        return "same name, middle name on one side; other evidence agrees"
    if given == "nickname":
        return "nickname, same surname; other evidence agrees"
    if given in ("differ", "prefix") and (_shortened(a, pa, pb) or _shortened(b, pb, pa)):
        return "given name shortened, same surname; other evidence agrees"
    if given == "initial" and (pa.middle if len(pa.given_primary or "") == 1 else pb.middle):
        return "initials agree with the full name; other evidence agrees"
    return None


def same_person(a: str, b: str, *, surname_words: frozenset[str] = frozenset()) -> bool:
    """Names that can be one person: nothing differs and the surnames agree (`Greg W` ~ `Greg Wexley`)."""
    c = compare_names(a, b, surname_words=surname_words)
    return (
        c.level >= Level.MODERATE
        and c.components.get("given") not in ("differ", "prefix")
        and c.components.get("surname") not in ("differ", "unknown")
    )


def mixes_scripts(name: str) -> bool:
    """A word mixing scripts or styled letters (`prοvide` with a Greek `ο`, `𝖯𝗋𝗈𝗏𝗂𝖽𝖾`): look-alikes."""
    for word in name.split():
        scripts = {unicodedata.name(ch, "?").split(" ")[0] for ch in word if ch.isalpha()}
        if len(scripts) > 1 or "MATHEMATICAL" in scripts:
            return True
    return False


def handle_spells(name: str, other: str) -> bool:
    """One of the two is a one-word handle spelling the other: given (a nickname, or its initial) + surname."""
    words, other_words = _merge_words(name), _merge_words(other)
    handle, full = (words[0], parse_name(other)) if len(words) == 1 else (other_words[0], parse_name(name))
    given, surname = fold(full.given_primary or ""), fold(full.primary_surname or "")
    if not given or not surname or len(handle) <= len(surname):
        return False
    if handle.startswith(surname):
        rest = handle[len(surname) :]
    elif handle.endswith(surname):
        rest = handle[: -len(surname)]
    else:
        return False
    return rest in (given, given[:1]) or (len(rest) > 1 and share_nickname_root(rest, b=given))


def _merge_words(name: str) -> list[str]:
    """The words compared: copy marker and apostrophes dropped (`O'Reilly` = `OReilly`)."""
    return tokens(to_latin(strip_copy_marker(name).translate(_APOSTROPHES)))


def _same_words_plus_initials(words: list[str], other_words: list[str]) -> bool:
    """The same words in another order, one side adding only initials (`Wexley Greg` / `Greg C. Wexley`)."""
    short, long = sorted((words, other_words), key=len)
    extra = Counter(long) - Counter(short)
    if Counter(short) - Counter(long) or any(len(w) > 1 for w in extra.elements()):
        return False
    return [w for w in long if w in short] != short  # the order differs, not just an added initial


def _core(parsed: ParsedName) -> tuple:
    return tuple(tuple(fold(to_latin(w)) for w in part) for part in (parsed.given, parsed.middle, parsed.surnames))


def _generation(parsed: ParsedName) -> set[str]:
    return set(parsed.suffixes) & GENERATIONAL_SUFFIXES


def _shortened(raw: str, short: ParsedName, full: ParsedName) -> bool:
    """`Bartholom. Wexley` for `Bartholomew Wexley`: the given name cut short and marked with a period."""
    cut, whole = fold(short.given_primary or ""), fold(full.given_primary or "")
    return 3 <= len(cut) < len(whole) and whole.startswith(cut) and bool(re.search(rf"\b{re.escape(cut)}\.", fold(raw)))


def short_name_refers_to(short: str, fuller: str) -> bool:
    """Can `Greg` / `Mr. Wexley` / `Wexley` be this fuller name? First name, nickname or surname."""
    s, f = parse_name(short), parse_name(fuller)
    word = fold(to_latin((s.given or s.surnames or ("",))[0]))
    titled = bool(set(s.prefixes) & {"mr", "mrs", "ms", "miss", "dr", "prof"})
    surname = fold(to_latin(f.primary_surname)) if f.primary_surname else ""
    given = fold(to_latin(f.given_primary)) if f.given_primary else ""
    if not word:
        return False
    if word == surname:
        return True
    return not titled and bool(given) and (word == given or share_nickname_root(word, b=given))
