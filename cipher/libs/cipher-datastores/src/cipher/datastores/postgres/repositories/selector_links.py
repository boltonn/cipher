"""Which person/org owns an email address, from header evidence (`has_selector`).

A header slot pairs a display name with an address. One pairing proves little -- a
parent writing from a child's account, "Priya" on a Wayfair on-behalf-of address, a
name the resolver mis-matched on surname alone. So an actor is linked to an address
only when the evidence says it's theirs:

* the address spells their name or initials (`gwexley04` -> Greg, `tfwexley.net` ->
  E. F.), seen with them at least once; or
* their name dominates the address's header slots: >= `_MIN_SHARE` of its named
  emails and >= `_MIN_EMAILS`. A slot counts toward an actor when its name agrees
  with theirs -- resolved to them (and not a different given name: "Ruth Wexley"
  mis-resolved to Theodore doesn't count) or still unresolved ("Greg Wexley" counts
  toward Greg W).

The name an address sends under is its owner's own choice; a name on a To/Cc slot is
whatever the sender typed ("Theodore Wexley" from a building's mailing system, "Unit 712
West"). So when an address has sent at least `_MIN_EMAILS` emails, only its From slots
count toward dominance (an address that spells a candidate still needs just one slot of any kind). A label one sender puts on several addresses in the same email
(a team list all named "AC Crusaders", spam naming every recipient after itself) is no
evidence at all and is dropped before this point (`plan_header_selector_links`).

When the address spells one candidate's name, candidates it doesn't spell are not
linked from dominance alone. A bare surname ("Wexley", when "Greg Wexley" is also a
candidate) never counts as spelled: `wexley213` is the family's name, not that entity's.
"""

from dataclasses import dataclass
from functools import lru_cache

from cipher.names import (
    AddressAgreement,
    Level,
    address_name_agreement,
    compare_names,
    is_role_address,
    parse_name,
    tokens,
)

_MIN_EMAILS = 3
_MIN_SHARE = 0.5
_AGREEING_GIVEN = frozenset({"exact", "nickname", "initial"})


@dataclass(frozen=True)
class HeaderEvidence:
    """Emails whose header slot paired `name` (resolved to `resolved_id`, or not) with an address."""

    address_id: str
    address: str
    name: str
    resolved_id: str | None
    emails: int
    is_sender: bool = False


@lru_cache(maxsize=100_000)
def _names_agree(name: str, actor_name: str) -> bool:
    comparison = compare_names(name, actor_name)
    if comparison.level >= Level.STRONG:  # identical / transliteration-identical carry no components
        return True
    components = comparison.components
    return components.get("given") in _AGREEING_GIVEN and components.get("surname") != "differ"


def _is_bare_surname(name: str, surnames: set[str]) -> bool:
    """A lone `Wexley` next to a `Greg Wexley` candidate: a family name, not anyone's own."""
    words = tokens(name)
    return len(words) == 1 and words[0] in surnames


def _support(rows: list[HeaderEvidence], actor: str, actor_name: str) -> int:
    return sum(row.emails for row in rows if row.resolved_id in (actor, None) and _names_agree(row.name, actor_name))


def decide_header_links(evidence: list[HeaderEvidence], actor_names: dict[str, str]) -> set[tuple[str, str]]:
    """`(actor_id, address_id)` pairs to link. `actor_names` maps candidate actor ids to display names."""
    by_address: dict[str, list[HeaderEvidence]] = {}
    for row in evidence:
        by_address.setdefault(row.address_id, []).append(row)

    links: set[tuple[str, str]] = set()
    for address_id, rows in by_address.items():
        candidates = {row.resolved_id for row in rows if row.resolved_id in actor_names}
        address = rows[0].address
        if not candidates or is_role_address(address):
            continue
        surnames = {
            word
            for actor in candidates
            if len(tokens(actor_names[actor])) > 1
            for word in parse_name(actor_names[actor]).surnames
        }
        spelled = {
            actor
            for actor in candidates
            if not _is_bare_surname(actor_names[actor], surnames)
            and address_name_agreement(address, [actor_names[actor]]) == AddressAgreement.MATCH
        }
        sent = [row for row in rows if row.is_sender]
        owner_rows = sent if sum(row.emails for row in sent) >= _MIN_EMAILS else rows
        owner_total = sum(row.emails for row in owner_rows)
        for actor in candidates:
            if spelled and actor not in spelled:
                continue
            if actor in spelled and _support(rows, actor, actor_names[actor]) >= 1:
                links.add((actor, address_id))
                continue
            support = _support(owner_rows, actor, actor_names[actor])
            if support >= _MIN_EMAILS and support / owner_total >= _MIN_SHARE:
                links.add((actor, address_id))
    return links
