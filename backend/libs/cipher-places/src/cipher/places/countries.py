"""Countries as CIPHER stores them: ISO 3166-1 alpha-2 (`US`), read from any printed form."""

from functools import cache

from cipher.places.gazetteer import Gazetteer, Place, PlaceKind


@cache
def _gazetteer() -> Gazetteer:
    return Gazetteer.load()


def country_code(value: str | None) -> str | None:
    """`US`, `usa`, `United States`, `American`, `Deutschland` → the alpha-2 code; None when it names no one country."""
    if not value or not value.strip():
        return None
    place = _gazetteer().country(" ".join(value.split()))
    return place.country_code if place else None


@cache
def countries() -> list[Place]:
    """One place per alpha-2 code (the most populous where territories share one), by name."""
    best: dict[str, Place] = {}
    for place in _gazetteer().places(kind=PlaceKind.COUNTRY):
        code = place.country_code
        if code and (code not in best or place.population > best[code].population):
            best[code] = place
    return sorted(best.values(), key=lambda place: place.name)
