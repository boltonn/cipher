"""Native fake people for marked translation."""

import random
import sys
from pathlib import Path

import pytest

pytest.importorskip("faker")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from translate_marked import native_people  # noqa: E402  # ty: ignore[unresolved-import]

FEMALE_RU = ("а", "я")


def _people(text: str, *surfaces: str, lang: str = "rus", seed: int = 0) -> dict[str, str]:
    spans = [{"start": (s := text.index(x)), "end": s + len(x), "label": "person.name"} for x in surfaces]
    return native_people(text, spans, lang=lang, rng=random.Random(seed))


@pytest.mark.parametrize("seed", range(40))
def test_russian_names_keep_one_gender(seed: int) -> None:
    fake = _people("Greg T. Wexley wrote", "Greg T. Wexley", seed=seed)["Greg T. Wexley"]
    first, middle, last = fake.split()
    female = middle.endswith("на")
    assert female != middle.endswith("ич")
    assert last.endswith(FEMALE_RU) == female


def test_given_name_shared_and_comma_order_kept() -> None:
    people = _people("Greg Wexley, then Greg, then WEXLEY, ZOE", "Greg Wexley", "Greg", "WEXLEY, ZOE")
    assert people["Greg"] == people["Greg Wexley"].split()[0]
    assert len(people["WEXLEY, ZOE"].split()) == 2


def test_no_locale_keeps_names() -> None:
    assert _people("Greg Wexley", "Greg Wexley", lang="srp") == {}
