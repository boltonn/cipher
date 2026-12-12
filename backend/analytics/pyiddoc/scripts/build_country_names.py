"""Build `src/pyiddoc/data/country_names.json` (name -> ICAO / ISO 3166 alpha-3) from Natural Earth.

Run from the repo root after updating libs/cipher-places/data/src/ne_10m_admin_0_countries.geojson:
`uv run --no-sync python analytics/pyiddoc/scripts/build_country_names.py`.
"""

import json
from pathlib import Path

SOURCE = Path("libs/cipher-places/data/src/ne_10m_admin_0_countries.geojson")
TARGET = Path("analytics/pyiddoc/src/pyiddoc/data/country_names.json")
NAME_FIELDS = ("NAME", "NAME_LONG", "FORMAL_EN", "NAME_CIAWF", "NAME_SORT", "NAME_ALT")
LANGUAGE_FIELDS = (
    "NAME_EN",
    "NAME_RU",
    "NAME_UK",
    "NAME_ZH",
    "NAME_ZHT",
    "NAME_FA",
    "NAME_AR",
    "NAME_FR",
    "NAME_ES",
    "NAME_DE",
)


def main() -> None:
    """Write every English and target-language name of each country with its alpha-3 code."""
    names: dict[str, str] = {}
    for feature in json.loads(SOURCE.read_text())["features"]:
        properties = feature["properties"]
        code = next(
            (
                properties[f]
                for f in ("ISO_A3", "ISO_A3_EH", "ADM0_A3")
                if isinstance(properties.get(f), str) and properties[f] != "-99"
            ),
            None,
        )
        if code is None:
            continue
        for field in (*NAME_FIELDS, *LANGUAGE_FIELDS):
            value = properties.get(field)
            if isinstance(value, str) and value.strip():
                names.setdefault(value.strip().casefold(), code)
    TARGET.write_text(json.dumps(dict(sorted(names.items())), ensure_ascii=False, indent=0) + "\n")
    print(f"{len(names)} names -> {TARGET}")


if __name__ == "__main__":
    main()
