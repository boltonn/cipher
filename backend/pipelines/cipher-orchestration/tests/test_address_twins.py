from cipher.orchestration.address_twins import same_person


def test_same_person_on_one_address():
    """Nickname, initial and middle-initial forms agree; a different given name never does."""
    assert same_person("Greg W", "Greg Wexley")
    assert same_person("Greg Wexley", "Gregory Wexley")
    assert same_person("Gregory C Wexley", "Greg Wexley")
    assert same_person("wexley", "Greg Wexley", surname_words=frozenset({"wexley"}))
    assert not same_person("Priya Wexley", "Greg Wexley")
    assert not same_person("Theodore Wexley", "Greg Wexley")
    assert not same_person("Greg", "Greg Wexley")
