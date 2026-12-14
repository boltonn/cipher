"""`Gazetteer.country` against the committed index: a country as printed on a document or form."""

import pytest

from cipher.places import Gazetteer


@pytest.fixture(scope="module")
def gazetteer() -> Gazetteer:
    return Gazetteer.load()


@pytest.mark.parametrize(
    ("printed", "alpha3"),
    [
        ("DEU", "DEU"),
        ("de", "DEU"),
        ("U.S.", "USA"),
        ("usa", "USA"),
        ("UK", "GBR"),
        ("FR", "FRA"),  # not Clipperton I., which shares France's codes
        ("FRA", "FRA"),
        ("American", "USA"),
        ("British citizen", "GBR"),
        ("Deutsch", "DEU"),
        ("Российская Федерация", "RUS"),
        ("Korea, Rep.", "KOR"),
        ("Iran (Islamic Republic of)", "IRN"),
        ("Georgian", "GEO"),
    ],
)
def test_country(gazetteer: Gazetteer, printed: str, alpha3: str) -> None:
    country = gazetteer.country(printed)
    assert country is not None and country.country_code3 == alpha3


@pytest.mark.parametrize("printed", ["Saint Martin", "Philadelphia", "XX", ""])
def test_not_one_country(gazetteer: Gazetteer, printed: str) -> None:
    """Split islands, cities and unknown codes name no single country."""
    assert gazetteer.country(printed) is None


def test_nationality_words_are_not_place_mentions(gazetteer: Gazetteer) -> None:
    assert gazetteer.candidates("French") == []
    assert [p.name for p in gazetteer.candidates("PHL")] == ["Philadelphia"]


@pytest.mark.parametrize(
    ("printed", "alpha2"),
    [("USA", "US"), ("us", "US"), ("United States", "US"), ("American", "US"), ("GBR", "GB"), ("Nowhere", None)],
)
def test_country_code(printed: str, alpha2: str | None) -> None:
    from cipher.places import country_code

    assert country_code(printed) == alpha2


def test_countries_one_per_code() -> None:
    from cipher.places import countries

    found = countries()
    codes = [place.country_code for place in found]
    assert len(codes) == len(set(codes)) > 190
    assert next(place for place in found if place.country_code == "FR").name == "France"
