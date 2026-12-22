"""Common given names and surnames per country and script, for fake people where Faker has no fitting locale.

Faker has no Serbian, Macedonian, Belarusian or Kazakh locale, and its Egyptian, Emirati and Jordanian Arabic
locales give English names. A local LLM lists common names for each (language, country) below in that
language's script; names outside that script are left out, and a region where many are is dropped. Writes
``src/nerd/data/regional_names.json`` (``translate_marked.py`` reads it), so swaps stay offline.

Local models only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync python analytics/nerd/scripts/regional_names.py
"""

import argparse
import asyncio
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger
from openai import AsyncOpenAI
from openai.types.shared_params import ResponseFormatJSONSchema

OUT = Path(__file__).resolve().parents[1] / "src" / "nerd" / "data" / "regional_names.json"
REGIONS: dict[str, dict[str, tuple[str, str]]] = {
    "srp": {"RS": ("Serbia", "Serbian Cyrillic"), "BA": ("Republika Srpska, Bosnia", "Serbian Cyrillic")},
    "mkd": {"MK": ("North Macedonia", "Macedonian Cyrillic")},
    "bel": {"BY": ("Belarus", "Belarusian Cyrillic (Belarusian spelling, not Russian)")},
    "kaz": {"KZ": ("Kazakhstan (ethnic Kazakh names)", "Kazakh Cyrillic")},
    "ara": {
        country: (name, "Arabic script")
        for country, name in {
            "SA": "Saudi Arabia",
            "AE": "United Arab Emirates",
            "EG": "Egypt",
            "IQ": "Iraq",
            "JO": "Jordan",
            "SY": "Syria",
            "LB": "Lebanon",
            "MA": "Morocco",
            "DZ": "Algeria",
        }.items()
    },
}
KINDS = ("male_given", "female_given", "male_surname", "female_surname")
SCRIPTS = {"Cyrillic": re.compile(r"^[\u0400-\u04FF' -]+$"), "Arabic": re.compile(r"^[\u0600-\u06FF ]+$")}
PROMPT = (
    "List common real names of people from {country}, written in {script} exactly as they are written there.\n"
    "Return JSON with four lists of 30 distinct entries each: male_given, female_given, male_surname, "
    "female_surname (the female form of each surname where the language inflects it, else the same surnames). "
    "Use a realistic mix of very common and less common names. Names only, no transliterations or notes."
)
SCHEMA = {
    "type": "object",
    "properties": {kind: {"type": "array", "items": {"type": "string"}} for kind in KINDS},
    "required": list(KINDS),
}
RESPONSE_FORMAT: ResponseFormatJSONSchema = {"type": "json_schema", "json_schema": {"name": "names", "schema": SCHEMA}}
ROUNDS = 4
# Serbian Latin to Cyrillic, one letter for one (digraphs first)
_SR_DIGRAPHS = {"lj": "љ", "nj": "њ", "dž": "џ", "Lj": "Љ", "Nj": "Њ", "Dž": "Џ", "LJ": "Љ", "NJ": "Њ", "DŽ": "Џ"}
_SR_LETTERS = dict(
    zip(
        "abvgdđežzijklmnoprstćufhcčšABVGDĐEŽZIJKLMNOPRSTĆUFHCČŠ",
        "абвгдђежзијклмнопрстћуфхцчшАБВГДЂЕЖЗИЈКЛМНОПРСТЋУФХЦЧШ",
        strict=True,
    )
)


def serbian_cyrillic(name: str) -> str:
    """A Serbian Latin name in Serbian Cyrillic; already-Cyrillic text is unchanged."""
    for latin, cyrillic in _SR_DIGRAPHS.items():
        name = name.replace(latin, cyrillic)
    return "".join(_SR_LETTERS.get(ch, ch) for ch in name)


_PATRONYMIC = re.compile(r"(?:ұлы|қызы|ович|евич|овна|евна|ич)$")


def tidy(lang: str, lists: dict[str, list[str]]) -> dict[str, list[str]]:
    """The lists with what the model gets wrong fixed.

    Arabic family names don't inflect, so women share the men's list (a bare `أبو` dropped); a feminine
    Belarusian, Kazakh or Macedonian list keeps feminine forms only; patronymics aren't given names.
    """
    lists = {kind: [n for n in names if len(n) > 1] for kind, names in lists.items()}
    if lang == "ara":
        surnames = [n for n in lists["male_surname"] if n != "أبو"]
        return lists | {"male_surname": surnames, "female_surname": surnames}
    for kind in ("male_given", "female_given"):
        lists[kind] = [n for n in lists[kind] if not _PATRONYMIC.search(n.split()[-1])]
    if lang in ("bel", "kaz", "mkd"):
        lists["female_surname"] = [n for n in lists["female_surname"] if n.endswith(("а", "ая"))]
        lists["male_surname"] = [n for n in lists["male_surname"] if not n.endswith(("а", "ая"))]
    return lists


async def names_for(client: AsyncOpenAI, *, model: str, country: str, script: str) -> dict[str, list[str]] | None:
    """The four lists for one country from `ROUNDS` asks merged, entries outside `script` left out; None if many are."""
    merged: dict[str, set[str]] = {kind: set() for kind in KINDS}
    for attempt in range(ROUNDS):
        completion = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": PROMPT.format(country=country, script=script)}],
            temperature=0.3 + 0.2 * attempt,
            max_tokens=4000,
            response_format=RESPONSE_FORMAT,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        try:
            lists = json.loads(completion.choices[0].message.content or "{}")
        except json.JSONDecodeError:
            continue
        for kind in KINDS:
            merged[kind] |= {n.strip() for n in lists.get(kind, []) if isinstance(n, str) and n.strip()}
    if "Serbian" in script:
        merged = {kind: {serbian_cyrillic(n) for n in names} for kind, names in merged.items()}
    pattern = next(p for key, p in SCRIPTS.items() if key in script)
    stray = [n for names in merged.values() for n in names if not pattern.fullmatch(n)]
    cleaned = {kind: sorted(n for n in names if pattern.fullmatch(n)) for kind, names in merged.items()}
    sizes = {kind: len(names) for kind, names in cleaned.items()}
    # a few garbled entries are dropped; many mean the model doesn't know the script, so the region is dropped
    if len(stray) > 0.05 * sum(len(names) for names in merged.values()) or min(sizes.values()) < 25:
        logger.warning(f"{country}: dropped ({len(stray)} names outside {script}, e.g. {stray[:3]}; sizes {sizes})")
        return None
    if stray:
        logger.info(f"{country}: {len(stray)} names outside {script} left out, e.g. {stray[:3]}")
    return cleaned


async def main_async(*, out: Path) -> None:
    """Ask for every region's names and write the ones that pass."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    model = os.environ["LLM__MODEL"]
    jobs = [(lang, code, *spec) for lang, countries in REGIONS.items() for code, spec in countries.items()]
    results = await asyncio.gather(*(names_for(client, model=model, country=c, script=s) for _, _, c, s in jobs))
    found: dict[str, dict[str, dict[str, list[str]]]] = {}
    for (lang, code, _, _), lists in zip(jobs, results, strict=True):
        if lists:
            found.setdefault(lang, {})[code] = tidy(lang, lists)
    out.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n")
    logger.info(f"{sum(len(c) for c in found.values())} of {len(jobs)} regions -> {out}")


def main() -> None:
    """Parse arguments and list names."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT)
    asyncio.run(main_async(out=parser.parse_args().out))


if __name__ == "__main__":
    main()
