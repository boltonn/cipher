"""Translate PII-swapped labelled texts into the target languages with a local LLM, keeping the labels.

Takes `synth.py swap` output. For each language a stable sample of texts is cut to about `--max-chars`
(at a paragraph break, never inside a span). Person names become that language's names (Faker) and
addresses become that country's addresses (``nerd.data.world_addresses``), then every span is wrapped in a
tag (`<per>`, `<org>`, `<prd>`, `<loc>`, `<adr>`) and the model translates the text around them. A translation is
kept only if every tag comes back, in order, with person and address contents unchanged; spans are read
from the tags. Rows go to `<out-dir>/<lang>.jsonl` (resumable) for `synth.py bio --lang <lang>`.

Local models only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync --offline --with faker python analytics/nerd/scripts/translate_marked.py \
        ~/data/ner/rag/swapped.jsonl --out-dir ~/data/ner/rag/translated --per-language 600
"""

import argparse
import asyncio
import hashlib
import json
import os
import random
import re
import time
from functools import cache
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger
from nerd.data.pii_swap import ADDRESS, ORG, PERSON, PLACE, PRODUCT, shape_like
from nerd.data.world_addresses import LANGUAGES, fake_address
from openai import APIError, AsyncOpenAI
from tqdm.asyncio import tqdm

NAMES = {"rus": "Russian", "ukr": "Ukrainian", "bel": "Belarusian", "kaz": "Kazakh", "bul": "Bulgarian"}
NAMES |= {"srp": "Serbian (Cyrillic script)", "mkd": "Macedonian", "ara": "Arabic", "fas": "Persian (Farsi)"}
NAMES |= {"zho": "Simplified Chinese"}
TAGS = {PERSON: "per", ORG: "org", PRODUCT: "prd", PLACE: "loc", ADDRESS: "adr"}
LABEL_OF = {tag: label for label, tag in TAGS.items()}
_TAG = re.compile(r"<(per|org|prd|loc|adr)>(.*?)</\1>", re.S)
INSTRUCTIONS = (
    "Translate the user's text into {language}, the way a native speaker would write this email or web page. "
    "Names and places are wrapped in tags: <per> person, <org> organization, <prd> product, <loc> place, "
    "<adr> street address.\n"
    "- Keep every tag pair, in the same order, around the same entity. Never add, drop or merge tags.\n"
    "- Copy the contents of <per> and <adr> tags exactly, character for character.\n"
    "- Inside <org>, <prd> and <loc>, write the name as {language} text would: the usual {language} name of a "
    "well-known place, a transliteration, or the original Latin spelling for brands usually left in Latin.\n"
    "- Keep line breaks, blank lines, list markers, separators, numbers, odd spacing and capitalisation habits.\n"
    "- Return only the translated text."
)


@cache
def _faker(locale: str):  # noqa: ANN202 -- faker is an optional, offline-installed extra
    from faker import Faker

    return Faker(locale)


def cut(text: str, spans: list[dict], *, max_chars: int) -> tuple[str, list[dict]]:
    """The text up to a paragraph (or line) break near `max_chars` that is outside every span."""
    if len(text) <= max_chars:
        return text, spans
    inside = {i for s in spans for i in range(s["start"], s["end"])}
    breaks = [m.start() for m in re.finditer(r"\n\n|\n", text[: max_chars + 1]) if m.start() not in inside]
    end = max((b for b in breaks if b > max_chars // 2), default=max_chars)
    while end in inside:
        end -= 1
    return text[:end], [s for s in spans if s["end"] <= end]


def name_part(fake, *, kind: str, gender: str) -> str:  # noqa: ANN001 -- faker is an optional extra
    """A `kind` ("first", "middle", "last") name of `gender`; ungendered or a given name where the locale has none."""
    for attr in (f"{kind}_name_{gender}", f"{kind}_name"):
        if hasattr(fake, attr):
            return getattr(fake, attr)()
    return getattr(fake, f"first_name_{gender}")()


_NAME_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")


# Names from `regional_names.py` where Faker has no locale for the country; the rest of the time (or with no
# list) Faker's locale for the language. Belarus and Kazakhstan write many Russian names too.
_REGIONAL_NAMES: dict[str, dict[str, dict[str, list[str]]]] = json.loads(
    (Path(__file__).resolve().parents[1] / "src" / "nerd" / "data" / "regional_names.json").read_text()
)
_REGIONAL_SHARE = {"bel": 0.8, "kaz": 0.7}


class _RegionalNames:
    """Faker-like `first`/`last`/`middle` name parts drawn from one country's lists."""

    def __init__(self, lists: dict[str, list[str]], rng: random.Random) -> None:
        self.lists, self.rng = lists, rng

    def part(self, *, kind: str, gender: str) -> str:
        """A given name for `first` and `middle` (a father's name, as Arabic chains them), else a surname."""
        return self.rng.choice(self.lists[f"{gender}_surname" if kind == "last" else f"{gender}_given"])


def native_people(
    text: str, spans: list[dict], *, lang: str, rng: random.Random, country: str | None = None
) -> dict[str, str]:
    """One native fake per distinct person surface, one gender per person, written the way the original was.

    Each name word is swapped in place, so everything around the words stays: `Surname, Given` order and comma,
    initials (`T.` -> a native initial), ALL CAPS / lower case, dots and odd spacing. `Greg` and `Greg Wexley`
    share a given name; middle words become patronymics where the locale has them.
    """
    locale = LANGUAGES[lang][1]
    lists = _REGIONAL_NAMES.get(lang, {}).get(country or "")
    regional = _RegionalNames(lists, rng) if lists and rng.random() < _REGIONAL_SHARE.get(lang, 1.0) else None
    if locale is None and regional is None:
        return {}
    fake = _faker(locale) if locale else None
    if fake is not None:
        fake.seed_instance(rng.random())
    genders: dict[str, str] = {}
    words: dict[tuple[str, str, str], str] = {}
    mapping: dict[str, str] = {}
    for span in spans:
        if span["label"] != PERSON:
            continue
        surface = text[span["start"] : span["end"]]
        if surface in mapping:
            continue
        tokens = list(_NAME_WORD.finditer(surface))
        if not tokens:
            continue
        given = 1 if len(tokens) > 1 and "," in surface[tokens[0].end() : tokens[1].start()] else 0
        gender = genders.setdefault(tokens[given].group().casefold(), rng.choice(["male", "female"]))
        if lang == "zho":
            mapping[surface] = words.setdefault((surface.casefold(), gender, ""), getattr(fake, f"name_{gender}")())
            continue
        pieces, pos = [], 0
        for i, token in enumerate(tokens):
            real = token.group()
            kind = "first" if i == given or len(tokens) == 1 else "last" if i in (0, len(tokens) - 1) else "middle"
            key = (real.casefold(), gender, kind)
            if key not in words:
                words[key] = (
                    regional.part(kind=kind, gender=gender) if regional else name_part(fake, kind=kind, gender=gender)
                )
            native = words[key][:1] if len(real) == 1 else words[key]
            pieces += [surface[pos : token.start()], shape_like(native, real)]
            pos = token.end()
        mapping[surface] = "".join([*pieces, surface[pos:]])
    return mapping


def marked(text: str, spans: list[dict], *, lang: str, rng: random.Random) -> tuple[str, list[tuple[str, str]]]:
    """The tagged text to translate, and each tag's `(tag, contents)` in order."""
    country = rng.choice(LANGUAGES[lang][0])
    people = native_people(text, spans, lang=lang, rng=rng, country=country)
    pieces: list[str] = []
    expected: list[tuple[str, str]] = []
    pos = 0
    for span in sorted(spans, key=lambda s: s["start"]):
        if span["start"] < pos:
            continue
        surface = text[span["start"] : span["end"]]
        if span["label"] == PERSON:
            surface = people.get(surface, surface)
        elif span["label"] == ADDRESS:
            surface = fake_address(lang, rng, country=country)
        tag = TAGS[span["label"]]
        pieces += [text[pos : span["start"]], f"<{tag}>{surface}</{tag}>"]
        expected.append((tag, surface))
        pos = span["end"]
    pieces.append(text[pos:])
    return "".join(pieces), expected


def unmark(translated: str, expected: list[tuple[str, str]], *, keep_persons: bool) -> tuple[str, list[dict]] | None:
    """Plain text and spans from the tagged translation; None if a tag was lost, added or changed."""
    found = list(_TAG.finditer(translated))
    if [m.group(1) for m in found] != [tag for tag, _ in expected]:
        return None
    text: list[str] = []
    spans: list[dict] = []
    pos = length = 0
    for match, (tag, surface) in zip(found, expected, strict=True):
        inner = match.group(2).strip()
        if not inner or (tag == "adr" or (tag == "per" and keep_persons)) and inner != surface:
            return None
        before = translated[pos : match.start()]
        text.append(before)
        length += len(before)
        spans.append({"start": length, "end": length + len(inner), "label": LABEL_OF[tag]})
        text.append(inner)
        length += len(inner)
        pos = match.end()
    rest = translated[pos:]
    if re.search(r"</?(per|org|prd|loc|adr)>", rest) or any(re.search(r"</?(per|org|prd|loc|adr)>", t) for t in text):
        return None
    text.append(rest)
    return "".join(text), spans


def picked(doc_id: str, lang: str) -> float:
    """Stable per-language draw, so each language gets its own sample of texts."""
    return int(hashlib.md5(f"{lang}:{doc_id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


async def translate(client: AsyncOpenAI, *, model: str, lang: str, text: str) -> str | None:
    """The model's translation, or None after two failed calls."""
    for attempt in range(2):
        try:
            completion = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": INSTRUCTIONS.format(language=NAMES[lang])},
                    {"role": "user", "content": text},
                ],
                temperature=0.3,
                max_tokens=4096,
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            return completion.choices[0].message.content
        except APIError as error:
            logger.warning(f"translating to {lang} failed (attempt {attempt + 1}): {error}")
    return None


async def main_async(
    *, source: Path, out_dir: Path, langs: list[str], per_language: int, max_chars: int, concurrency: int
) -> None:
    """Translate a sample of `source` into each language."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    model = os.environ["LLM__MODEL"]
    rows = [r for line in source.read_text().split("\n") if line.strip() and (r := json.loads(line))["spans"]]
    out_dir.mkdir(parents=True, exist_ok=True)
    limit = asyncio.Semaphore(concurrency)
    for lang in langs:
        await translate_language(
            client,
            model=model,
            rows=rows,
            lang=lang,
            out=out_dir / f"{lang}.jsonl",
            per_language=per_language,
            max_chars=max_chars,
            limit=limit,
        )


async def translate_language(
    client: AsyncOpenAI,
    *,
    model: str,
    rows: list[dict],
    lang: str,
    out: Path,
    per_language: int,
    max_chars: int,
    limit: asyncio.Semaphore,
) -> None:
    """Translate a stable sample of `rows` into `lang`, appending to `out`."""
    done = (
        {json.loads(line)["source_id"] for line in out.read_text().split("\n") if line.strip()}
        if out.exists()
        else set()
    )
    sample = sorted(rows, key=lambda r: picked(r["doc_id"], lang))[:per_language]
    todo = [r for r in sample if r["doc_id"] not in done]
    kept = 0
    began = time.perf_counter()
    with out.open("a") as f:

        async def one(row: dict) -> None:
            nonlocal kept
            rng = random.Random(f"{lang}:{row['doc_id']}")
            text, spans = cut(row["text"], row["spans"], max_chars=max_chars)
            tagged, expected = marked(text, spans, lang=lang, rng=rng)
            async with limit:
                translated = await translate(client, model=model, lang=lang, text=tagged)
            result = unmark(translated, expected, keep_persons=LANGUAGES[lang][1] is not None) if translated else None
            record = {"doc_id": f"{row['doc_id']}:{lang}", "source_id": row["doc_id"], "kept": result is not None}
            if result is not None:
                kept += 1
                record |= {"text": result[0], "spans": result[1]}
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()

        await tqdm.gather(*(one(r) for r in todo), mininterval=30, desc=lang)
    print(
        f"{lang}: {kept}/{len(todo)} translations kept ({len(done)} already done), {time.perf_counter() - began:.0f} s -> {out}"
    )


def main() -> None:
    """Parse arguments and translate."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--langs", nargs="+", default=list(LANGUAGES))
    parser.add_argument("--per-language", type=int, default=600)
    parser.add_argument("--max-chars", type=int, default=1500)
    parser.add_argument("--concurrency", type=int, default=16)
    args = parser.parse_args()
    asyncio.run(
        main_async(
            source=args.source,
            out_dir=args.out_dir,
            langs=args.langs,
            per_language=args.per_language,
            max_chars=args.max_chars,
            concurrency=args.concurrency,
        )
    )


if __name__ == "__main__":
    main()
