"""Merge rules: names an analyst would accept on sight merge by default; anything less stays a suggestion."""

from cipher.names import merge_rule, same_person


def rule(a: str, b: str, *, evidence: bool = False, person: bool = True) -> str | None:
    return merge_rule(a, b, is_person=person, evidence=evidence)


def test_merge_rule():
    assert rule("Greg T. Wexley", "Greg T Wexley") == "same name"
    assert rule("Zoë Wexley", "Zoe Wexley") == "same name"
    assert rule("Greg Wexley(2", "Greg Wexley") == "same name"
    assert rule("Quillfield O'Hara", "Quillfield OHara") == "same name"
    assert rule("Wexley, Greg", "Greg Wexley") == "same name, surname first"
    assert rule("Greg CF Wexley", "Greg C. Wexley") == "same name, middle names agree"
    assert rule("Greg Theodore Wexley", "Greg T Wexley") == "same name, middle names agree"
    assert rule("Greg T Wexley", "Greg Wexley", evidence=True)
    assert rule("Wexley, Greg", "Gregory C. Wexley", evidence=True)
    assert rule("gregwexley", "Greg C. Wexley", evidence=True)
    assert rule("wexleyg", "Greg Wexley", evidence=True)
    assert rule("gregwexley", "Gregory C. Wexley", evidence=True)  # nickname in a handle
    assert rule("Wexley Greg", "Greg C. Wexley", evidence=True) == "same name, other order; other evidence agrees"
    assert rule("Greg Wexley PhD", "Greg Wexley") == "same name"  # a credential is not a generation
    assert rule("Greg Wexley", "Greg Wexley Jr", evidence=True) is None
    assert rule("Wexley Greg", "Greg Wexley") is None
    assert rule("Bartholom. Wexley", "Bartholomew Wexley") is None
    assert rule("G T Wexley", "Greg T Wexley") is None
    assert rule("G Wexley", "Greg Wexley", evidence=True) is None  # one initial could be anyone
    assert rule("Quillfield Air-ways", "Quillfield Airways", person=False) is None  # word breaks
    assert rule("Depart ment of Botany", "Department of Botany", person=False) is None
    assert rule("Quillfield Insurance", "Quillfield Insurance", person=False)
    assert rule("Quillfield Insurance", "𝖰𝗎𝗂𝗅𝗅𝖿𝗂𝖾𝗅𝖽 Insurance", person=False) is None  # look-alike
    assert rule("Greg T Wexley", "Greg Wexley") is None  # nothing else agrees
    assert rule("Wexley, Greg", "Gregory Wexley") is None
    assert rule("gregwexley", "Greg Wexley") is None
    assert rule("Greg T Wexley", "Greg R Wexley", evidence=True) is None
    assert rule("Greg Wexley", "Greg Wexley V", evidence=True) is None
    assert rule("G. Wexley", "Greg Wexley", evidence=True) is None  # a lone initial could be anyone
    assert rule("Wexley, Greg; Wexley, Zoe", "Greg Wexley", evidence=True) is None
    assert rule("Greg Wexley.doc", "Greg Wexley") is None
    assert rule("Wexley", "Wexley") is None
    assert rule("Bartholom. Wexley", "Bartholomew C. Wexley", evidence=True) == (
        "given name shortened, same surname; other evidence agrees"
    )
    assert rule("G T Wexley CPCU", "Greg T Wexley", evidence=True) == (
        "initials agree with the full name; other evidence agrees"
    )


def test_same_person_on_one_address():
    """Nickname, initial and middle-initial forms agree; a different given name never does."""
    assert same_person("Greg W", "Greg Wexley")
    assert same_person("Greg Wexley", "Gregory Wexley")
    assert same_person("Gregory C Wexley", "Greg Wexley")
    assert same_person("wexley", "Greg Wexley", surname_words=frozenset({"wexley"}))
    assert not same_person("Priya Wexley", "Greg Wexley")
    assert not same_person("Theodore Wexley", "Greg Wexley")
    assert not same_person("Greg", "Greg Wexley")


def test_given_name_prefix_is_never_merged_without_a_period_or_on_one_address():
    assert merge_rule("Theo Wexley", "Theodore Wexley", is_person=True, evidence=True) is None
    assert merge_rule("Theod. Wexley", "Theodore Wexley", is_person=True, evidence=True) is not None
    assert not same_person("Theo Wexley", "Theodore Wexley")
