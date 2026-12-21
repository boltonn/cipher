from cipher.names import pick_display_name, strip_titles


def test_full_name_beats_more_common_first_name():
    assert pick_display_name({"Petra": 40, "Petra Vasko": 3}, kind="person") == "Petra Vasko"


def test_full_given_name_beats_initial():
    assert pick_display_name({"J. Smith": 9, "John Smith": 1}, kind="person") == "John Smith"


def test_own_spelling_then_casing_then_frequency():
    assert (
        pick_display_name({"Petra Vasko": 2, "Petra VASKO": 5}, kind="person", own_names={"Petra VASKO"})
        == "Petra VASKO"
    )
    assert pick_display_name({"PETRA VASKO": 9, "Petra Vasko": 1}, kind="person") == "Petra Vasko"
    assert pick_display_name({"Vikram iyer": 3, "Vikram Iyer": 2}, kind="person") == "Vikram Iyer"


def test_accents_and_original_script_kept():
    assert pick_display_name({"Jose Garcia": 5, "José García": 1}, kind="person") == "José García"


def test_titles_dropped():
    assert strip_titles("Dr. Petra Vasko") == "Petra Vasko"
    assert pick_display_name({"Dr. Petra Vasko": 4}, kind="person") == "Petra Vasko"


def test_ties_are_alphabetical_not_arrival_order():
    names = {"Mcafee": 3, "McAfee": 3}
    assert pick_display_name(names, kind="organization") == pick_display_name(
        dict(reversed(names.items())), kind="organization"
    )


def test_everyday_name_beats_legal_name():
    assert pick_display_name({"DoorDash, Inc": 50, "DoorDash": 2}, kind="organization") == "DoorDash"
    assert pick_display_name({"Hinge Inc": 5, "Hinge": 5}, kind="organization") == "Hinge"


def test_full_name_beats_acronym():
    assert (
        pick_display_name({"FDA": 30, "Food and Drug Administration": 1}, kind="organization")
        == "Food and Drug Administration"
    )


def test_capitals_only_when_every_sighting_is():
    assert pick_display_name({"CORSAIR": 30, "Corsair": 2}, kind="organization") == "Corsair"
    assert pick_display_name({"CORSAIR": 30}, kind="organization") == "CORSAIR"


def test_particles_need_no_capital():
    assert (
        pick_display_name({"Ludwig van Beethoven": 3, "Ludwig Van Beethoven": 1}, kind="person")
        == "Ludwig van Beethoven"
    )


def test_middle_initial_is_not_a_legal_form():
    from cipher.names import has_legal_form

    assert not has_legal_form("Gregory C Wexley")
    assert not has_legal_form("Mary C. Wexley")
    assert has_legal_form("DoorDash, Inc")
    assert has_legal_form("Acme Co. Ltd")


def test_formal_given_name_over_short_form():
    assert pick_display_name({"Greg Wexley": 900, "Gregory Wexley": 40}, kind="person") == "Gregory Wexley"
    assert pick_display_name({"Greg Wexley": 900, "Greg W": 40}, kind="person") == "Greg Wexley"


def test_bare_surname_first_spelling_never_wins_when_a_comma_states_the_order():
    names = {"Wexley Greg": 4, "Wexley, Greg": 2, "Greg Wexley": 1}
    assert pick_display_name(names, kind="person") != "Wexley Greg"
    assert pick_display_name({"Wexley Greg": 4}, kind="person") == "Wexley Greg"


def test_list_counter_never_shows_in_the_display_name():
    """`Greg Wexley(2` counts as `Greg Wexley`: the counter NER glued on is never shown."""
    from cipher.names import pick_display_name

    assert pick_display_name({"Greg Wexley(2": 5, "Greg Wexley": 1}, kind="person") == "Greg Wexley"


def test_organization_name_saying_the_others_in_full_wins():
    names = {"Tallowmere Mens Soccer": 57, "Tallowmere University Men’s Soccer Team": 12, "Tallowmeres Men’s Soccer": 1}
    assert pick_display_name(names, kind="organization") == "Tallowmere University Men’s Soccer Team"


def test_the_or_team_around_an_organization_name_is_not_more_descriptive():
    assert pick_display_name({"Wexley Labs": 9, "The Wexley Labs Team": 3}, kind="organization") == "Wexley Labs"
