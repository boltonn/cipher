"""Choosing an entity's display name the way an analyst would.

`pick_display_name` ranks every spelling an entity is known by and returns the best one. The result
depends only on the spellings, their counts and which came from the entity itself -- never on the
order they arrived in -- so resolving a dataset in one run or in many passes names entities alike.

People: never a bare surname-first spelling another spelling shows the order of (`Wexley Greg` when
`Wexley, Greg` exists), then most complete (given name and surname, full given name over an initial, the formal given
name over its short form -- `Gregory` over `Greg` -- more name words),
then the person's own spelling (a structured field such as an email header), then well-formed
(mixed case, accents and original script kept), then most common, then alphabetical. Titles are
dropped from the result (`Dr. Petra Vasko` -> `Petra Vasko`).

Organizations: the full name over its acronym (`Food and Drug Administration` over `FDA`), the
everyday name over the legal one (`DoorDash` over `DoorDash, Inc`), then the organization's own
spelling, well-formed, most common, alphabetical.
"""

import re
from collections import Counter
from collections.abc import Collection, Mapping
from typing import Literal

from cipher.names.nicknames import is_short_form
from cipher.names.normalize import fold, strip_copy_marker
from cipher.names.org import has_legal_form, org_acronym, org_core
from cipher.names.parse import parse_name

NameKind = Literal["person", "organization", "other"]


def _well_formed(name: str) -> bool:
    """Mixed case (or a script without case): not `PETRA VASKO` or `petra vasko`."""
    return not name.isupper() and not name.islower()


def _capitalized_words(name: str) -> int:
    """Name words written with a capital (`Vikram Iyer` over `Vikram iyer`); particles like `van` don't count."""
    particles = set(parse_name(name).particles)
    return sum(1 for word in name.split() if word[:1].isupper() and fold(word) not in particles)


_ORG_NOISE = frozenset({"team", "r", "tm"})


def _org_words(name: str) -> frozenset[str]:
    """Words compared for coverage, without what doesn't describe the organization.

    The organization core (no `The` or legal form), nothing from a bracket on, no `Team` or ®, and a plural or possessive `s`
    dropped (`Men’s` = `Mens` = `Men`).
    """
    unbracketed = re.sub(r"\(.*$", "", name)  # `(NJ)`, `(no reply)`: a qualifier, not a description
    words = [w for w in org_core(unbracketed.replace("’", "").replace("'", "")) if w not in _ORG_NOISE]
    return frozenset(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def _covers(name: str, spellings: Collection[str]) -> int:
    """How many other spellings this one says in full, and more: the most descriptive organization name.

    `Rowan University Men’s Soccer Team` covers `Rowan Mens Soccer`.
    """
    words = _org_words(name)
    return sum(1 for other in spellings if other != name and _org_words(other) < words)


def _keeps_accents_or_script(name: str) -> bool:
    return any(ch.isalpha() and not ch.isascii() for ch in name)


def _person_rank(name: str) -> tuple:
    parsed = parse_name(name)
    words = [*parsed.given, *parsed.middle, *parsed.surnames]
    full_words = [w for w in words if len(w) > 1]
    full_given = any(len(w) > 1 for w in parsed.given)
    has_surname = bool(parsed.surnames or parsed.primary_surname)
    formal = not any(is_short_form(w) for w in parsed.given)
    return (full_given and has_surname, has_surname and bool(parsed.given), formal, len(full_words), len(words))


def _order(name: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parsed = parse_name(name)
    return tuple(fold(w) for w in parsed.given), tuple(fold(w) for w in parsed.surnames)


def _stated_orders(names: Collection[str]) -> set[tuple[tuple[str, ...], tuple[str, ...]]]:
    """`(given, surnames)` of the spellings that state their order with a comma (`Wexley, Greg`)."""
    return {_order(name) for name in names if "," in name}


def _contradicts_stated_order(name: str, stated: set[tuple[tuple[str, ...], tuple[str, ...]]]) -> bool:
    """A bare surname-first spelling (`Wexley Greg`) another spelling shows the order of (`Wexley, Greg`)."""
    if "," in name or not stated:
        return False
    given, surnames = _order(name)
    return bool(given and surnames) and (surnames, given) in stated


def _acronyms(names: Collection[str]) -> set[str]:
    """Acronyms of the multi-word organization names among `names`."""
    return {acronym for name in names if len(org_core(name)) >= 2 and (acronym := org_acronym(name))}


def _organization_rank(name: str, *, acronyms: set[str]) -> tuple:
    core = org_core(name)
    is_acronym = len(core) == 1 and core[0] in acronyms
    return (not is_acronym, not has_legal_form(name))


def strip_titles(name: str) -> str:
    """`Dr. Petra Vasko` -> `Petra Vasko`; a name that is only a title is kept."""
    prefixes = set(parse_name(name).prefixes)
    words = name.split()
    while len(words) > 1 and fold(words[0]).strip(".") in prefixes:
        words = words[1:]
    return " ".join(words)


def pick_display_name(names: Mapping[str, int], *, kind: NameKind, own_names: Collection[str] = frozenset()) -> str:
    """The best display name among `names` (spelling -> how many mentions use it).

    `own_names` are spellings the entity gave itself (email header display names, a signature,
    a contact card). Aliases with no mentions can be passed with a count of 0.

    Raises:
        ValueError: if `names` has no non-blank spelling.
    """
    spellings: Counter = Counter()
    for name, count in names.items():
        if name and (plain := strip_copy_marker(name.strip())):
            spellings[plain] += count  # `Greg Wexley(2` is `Greg Wexley`
    if not spellings:
        raise ValueError("no name to choose from")
    own = {name.strip() for name in own_names}
    acronyms = _acronyms(spellings) if kind == "organization" else set()
    stated_orders = _stated_orders(spellings) if kind == "person" else set()

    def rank(name: str) -> tuple:
        if kind == "person":
            specific = (not _contradicts_stated_order(name, stated_orders), *_person_rank(name))
        elif kind == "organization":
            specific = _organization_rank(name, acronyms=acronyms)
        else:
            specific = ()
        capitals = _capitalized_words(name) if kind == "person" else 0
        covers = _covers(name, spellings) if kind == "organization" else 0
        return (
            *specific,
            name in own,
            _well_formed(name),
            covers,
            capitals,
            _keeps_accents_or_script(name),
            spellings[name],
        )

    best_rank = max(rank(name) for name in spellings)
    best = min(name for name in spellings if rank(name) == best_rank)
    return strip_titles(best) if kind == "person" else best
