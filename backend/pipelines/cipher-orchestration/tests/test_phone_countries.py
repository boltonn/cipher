from cipher.orchestration.phone_countries import stated_countries


def test_national_phone_takes_the_country_stated_elsewhere():
    """`2158952372` folds into `+12158952372`; digits two countries share stay apart."""
    phones = {
        "us": "+12158952372",
        "us-national": "2158952372",
        "us-with-one": "12158952372",
        "uk": "+442079460958",
        "uk-national": "02079460958",
        "nowhere": "6175550123",
        "de": "+492079460958",
        "de-or-uk": "2079460958",
    }
    assert stated_countries(phones) == {"us-national": "us", "us-with-one": "us"}
    assert stated_countries({"uk": "+442079460958", "uk-national": "02079460958"}) == {"uk-national": "uk"}
