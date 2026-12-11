from cipher.datastores.postgres.repositories.selector_links import HeaderEvidence, decide_header_links

ACTORS = {"greg": "Greg W", "theodore": "Theodore Wexley", "priya": "Priya Wexley"}


def _row(address: str, name: str, resolved: str | None, emails: int, *, is_sender: bool = False) -> HeaderEvidence:
    return HeaderEvidence(
        address_id=address, address=address, name=name, resolved_id=resolved, emails=emails, is_sender=is_sender
    )


def test_spelled_address_goes_to_the_person_it_spells():
    """`gwexley04` is Greg's even though Theodore's name sits on it 182 times."""
    evidence = [
        _row("gwexley04@gmail.com", "Greg W", "greg", 930),
        _row("gwexley04@gmail.com", "Theodore Wexley", "theodore", 182),
    ]
    assert decide_header_links(evidence, ACTORS) == {("greg", "gwexley04@gmail.com")}


def test_misresolved_family_names_do_not_count_but_unresolved_matching_names_do():
    """`wexley213`: 'Ruth Wexley' resolved to Theodore is noise; unresolved 'Greg Wexley' supports Greg."""
    evidence = [
        _row("wexley213@yahoo.com", "Ruth Wexley", "theodore", 129),
        _row("wexley213@yahoo.com", "greggy wexley", "theodore", 20),
        _row("wexley213@yahoo.com", "Greg W", "greg", 6),
        _row("wexley213@yahoo.com", "Greg Wexley", None, 2429),
    ]
    assert decide_header_links(evidence, ACTORS) == {("greg", "wexley213@yahoo.com")}


def test_one_off_pairing_is_not_ownership():
    """A single 'Priya Wexley' on the family domain doesn't make it hers."""
    evidence = [
        _row("mail@tfwexley.net", "Ted Wexley", "theodore", 7),
        _row("mail@tfwexley.net", "Priya Wexley", "priya", 1),
    ]
    assert decide_header_links(evidence, ACTORS) == {("theodore", "mail@tfwexley.net")}


def test_on_behalf_of_name_on_a_company_address_is_not_linked():
    """A one-off "Priya" on a Wayfair on-behalf-of address is not ownership."""
    evidence = [
        _row("service@wayfair.com", "Priya", "priya", 2),
        _row("service@wayfair.com", "Wayfair", None, 300),
    ]
    assert decide_header_links(evidence, ACTORS) == set()


def test_role_mailbox_is_never_linked():
    """Cvent sends confirmations as "Greg Wexley <info@cvent.com>" -- the name is the recipient's."""
    evidence = [_row("info@cvent.com", "Greg W", "greg", 5)]
    assert decide_header_links(evidence, ACTORS) == set()


def test_sender_name_decides_over_labels_other_people_typed():
    """`wexley213` sends as Greg; a building's mailer addressing it to "Theodore Wexley" 200 times doesn't count."""
    evidence = [
        _row("wexley213@yahoo.com", "Greg Wexley", "greg", 40, is_sender=True),
        _row("wexley213@yahoo.com", "Theodore Wexley", "theodore", 200),
    ]
    assert decide_header_links(evidence, ACTORS) == {("greg", "wexley213@yahoo.com")}


def test_bare_surname_does_not_claim_the_address_it_spells():
    """`wexley213` spells "Wexley" (the family name), so that entity can't shut out Greg."""
    actors = {**ACTORS, "greg": "Greg Wexley", "wexley": "Wexley"}
    evidence = [
        _row("wexley213@yahoo.com", "Greg Wexley", "greg", 40, is_sender=True),
        _row("wexley213@yahoo.com", "wexley", "wexley", 30),
    ]
    assert decide_header_links(evidence, actors) == {("greg", "wexley213@yahoo.com")}
