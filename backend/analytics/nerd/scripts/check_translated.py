r"""Have a local LLM review `translate_marked.py` output against its English source; keep only rows that pass.

Each translated row is shown to the reviewer next to the English it came from (cut the same way), with its
spans as tags. People and addresses were deliberately replaced by native fakes, so only the rest has to
match. The reviewer answers in a fixed JSON shape: is the translation faithful and natural, which names are
untagged, which tags are partial, swallow extra words, are not names, have the wrong type, or are implausible
names (e.g. a male given name with a female surname). Verdicts go to `<out-dir>/<lang>.checks.jsonl`
(resumable); rows that pass every check go to `<out-dir>/<lang>.jsonl` for `synth.py bio --lang <lang>`.

Local Gemma only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync python analytics/nerd/scripts/check_translated.py \
        ~/data/ner/rag/swapped.jsonl ~/data/ner/rag/translated --out-dir ~/data/ner/rag/checked
"""

import argparse
import asyncio
import json
import os
from collections import Counter
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from loguru import logger
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError
from tqdm.asyncio import tqdm
from translate_marked import NAMES, TAGS, cut

Problem = Literal["partial", "extra_words", "not_a_name", "wrong_type", "implausible"]
INSTRUCTIONS = (
    "You review machine translations used to train a named-entity model. You get an English email and its "
    "{language} translation. In the translation, names are wrapped in tags: <per> person, <org> organization, "
    "<prd> product, <loc> place, <adr> street address. People and addresses were deliberately replaced with made-up {language} "
    "ones, so they do not have to match the English.\n"
    "Answer:\n"
    "- faithful: does the translation say what the English says (nothing important dropped, added or changed)?\n"
    "- natural: does it read like text a native {language} speaker would write?\n"
    "- untagged: every person, organization, product, place or street address name in the translation that has no tag, "
    "exactly as written there.\n"
    "- bad_tags: each tag whose contents are wrong, with problem partial (only part of the name is inside), "
    "extra_words (words that are not the name are inside), not_a_name, wrong_type (e.g. a company in <loc>), or "
    "implausible (a person name no {language} speaker has, such as a male given name with a female surname).\n"
    "Report only real problems; an empty list is the usual answer."
)


class BadTag(BaseModel):
    """One tag the reviewer rejects."""

    text: str
    problem: Problem


class Review(BaseModel):
    """The reviewer's verdict on one translation."""

    faithful: bool
    natural: bool
    untagged: list[str] = Field(default=[])
    bad_tags: list[BadTag] = Field(default=[])

    @property
    def passed(self) -> bool:
        """True when nothing is wrong."""
        return self.faithful and self.natural and not self.untagged and not self.bad_tags


def tagged(text: str, spans: list[dict]) -> str:
    """`text` with each span wrapped in its `translate_marked` tag."""
    pieces: list[str] = []
    pos = 0
    for span in sorted(spans, key=lambda s: s["start"]):
        tag = TAGS[span["label"]]
        pieces += [text[pos : span["start"]], f"<{tag}>{text[span['start'] : span['end']]}</{tag}>"]
        pos = span["end"]
    pieces.append(text[pos:])
    return "".join(pieces)


async def review(client: AsyncOpenAI, *, model: str, lang: str, english: str, translation: str) -> Review | None:
    """The reviewer's verdict, or None after two failed calls."""
    for attempt in range(2):
        try:
            completion = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": INSTRUCTIONS.format(language=NAMES[lang])},
                    {"role": "user", "content": f"English:\n{english}\n\n{NAMES[lang]}:\n{translation}"},
                ],
                temperature=0.0,
                max_tokens=1024,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "review", "schema": Review.model_json_schema()},
                },
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            return Review.model_validate_json(completion.choices[0].message.content or "")
        except (APIError, ValidationError) as error:
            logger.warning(f"reviewing {lang} failed (attempt {attempt + 1}): {error}")
    return None


async def check_language(
    client: AsyncOpenAI,
    *,
    model: str,
    lang: str,
    sources: dict[str, dict],
    translated: Path,
    out_dir: Path,
    max_chars: int,
    limit: asyncio.Semaphore,
) -> None:
    """Review every kept translation in `translated`, then write the passing rows."""
    rows = [r for line in translated.read_text().split("\n") if line.strip() and (r := json.loads(line))["kept"]]
    checks_path = out_dir / f"{lang}.checks.jsonl"
    checks = (
        {(c := json.loads(line))["doc_id"]: c for line in checks_path.read_text().split("\n") if line.strip()}
        if checks_path.exists()
        else {}
    )
    with checks_path.open("a") as f:

        async def one(row: dict) -> None:
            english, _ = cut(sources[row["source_id"]]["text"], [], max_chars=max_chars)
            async with limit:
                verdict = await review(
                    client, model=model, lang=lang, english=english, translation=tagged(row["text"], row["spans"])
                )
            if verdict is None:
                return
            record = {"doc_id": row["doc_id"], "passed": verdict.passed} | verdict.model_dump()
            checks[row["doc_id"]] = record
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()

        await tqdm.gather(*(one(r) for r in rows if r["doc_id"] not in checks), mininterval=30, desc=lang)
    passing = [r for r in rows if checks.get(r["doc_id"], {}).get("passed")]
    (out_dir / f"{lang}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in passing))
    reasons = Counter(
        reason
        for c in checks.values()
        for reason in (
            [] if c["faithful"] else ["unfaithful"],
            [] if c["natural"] else ["unnatural"],
            ["untagged"] if c["untagged"] else [],
            [b["problem"] for b in c["bad_tags"]],
        )
        for reason in reason
    )
    print(f"{lang}: {len(passing)}/{len(rows)} passed; problems {dict(reasons.most_common())}")


async def main_async(
    *, source: Path, translated_dir: Path, out_dir: Path, langs: list[str], max_chars: int, concurrency: int
) -> None:
    """Review each language's translations."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    model = os.environ["LLM__MODEL"]
    sources = {r["doc_id"]: r for line in source.read_text().split("\n") if line.strip() and (r := json.loads(line))}
    out_dir.mkdir(parents=True, exist_ok=True)
    limit = asyncio.Semaphore(concurrency)
    for lang in langs:
        translated = translated_dir / f"{lang}.jsonl"
        if translated.exists():
            await check_language(
                client,
                model=model,
                lang=lang,
                sources=sources,
                translated=translated,
                out_dir=out_dir,
                max_chars=max_chars,
                limit=limit,
            )


def main() -> None:
    """Parse arguments and review."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, help="synth.py swap output the translations came from")
    parser.add_argument("translated_dir", type=Path, help="translate_marked.py --out-dir")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--langs", nargs="+", default=list(NAMES))
    parser.add_argument("--max-chars", type=int, default=1500, help="the --max-chars translate_marked.py used")
    parser.add_argument("--concurrency", type=int, default=16)
    args = parser.parse_args()
    asyncio.run(
        main_async(
            source=args.source,
            translated_dir=args.translated_dir,
            out_dir=args.out_dir,
            langs=args.langs,
            max_chars=args.max_chars,
            concurrency=args.concurrency,
        )
    )


if __name__ == "__main__":
    main()
