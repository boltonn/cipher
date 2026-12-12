from cipher.orchestration.identity_document_links import _drops_given_names, _names_agree

SURNAMES = frozenset({"wexley"})


def test_first_given_name_dropped() -> None:
    assert _drops_given_names("GREGORY ALAN WEXLEY", "Thomas Gregory Alan Wexley")
    assert _drops_given_names("Wexley, Thomas Gregory", "Thomas Gregory Alan Wexley")


def test_initials_and_truncation() -> None:
    assert _drops_given_names("Gregory A Wexley", "Thomas Gregory Alan Wexley")
    assert _drops_given_names("THOMAS GREGORY AL WEXLEY", "Thomas Gregory Alan Wexley") is False  # 2-letter fragment


def test_different_people_stay_apart() -> None:
    assert not _drops_given_names("Edwin Wexley", "Thomas Gregory Alan Wexley")
    assert not _drops_given_names("Gregory Wexler", "Thomas Gregory Wexley")
    assert not _drops_given_names("Alan Gregory Wexley", "Thomas Gregory Alan Wexley")  # order matters


def test_any_keeper_alias_agrees() -> None:
    assert _names_agree(
        "GREGORY ALAN WEXLEY", ["Thomas G. Wexley", "Thomas Gregory Alan Wexley"], surname_words=SURNAMES
    )
    assert not _names_agree("Edwin Wexley", ["Thomas G. Wexley"], surname_words=SURNAMES)
