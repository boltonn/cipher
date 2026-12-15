"""Build nerd training corpora from LLM-labelled real text.

* ``swap`` -- `texts.jsonl` + `labels.jsonl` (``corpus.py``, ``llm_label.py``) -> `swapped.jsonl`: spans cleaned
  (address pieces joined, overlaps resolved), every person, organization and address replaced by a fake
  of the same shape, emails/URLs blanked, long digit runs randomized (``nerd.data.pii_swap``).
* ``bio`` -- one or more swapped JSONL files of one language -> `<out>/<corpus>-<lang>/{train,val}.parquet`
  in the training repo's row format.

Faker is used offline and outside the project's dependencies::

    uv run --no-sync --offline --with faker python analytics/nerd/scripts/synth.py swap
        ~/data/ner/rag/texts.jsonl ~/data/ner/rag/labels.jsonl --out ~/data/ner/rag/swapped.jsonl
    uv run --no-sync python analytics/nerd/scripts/synth.py bio ~/data/ner/rag/swapped.jsonl --lang eng
"""

import argparse
import hashlib
import importlib
import json
import random
import re
from collections import Counter
from pathlib import Path

import pandas as pd
from nerd.data.bio_rows import rows, split_of, words_with_tags
from nerd.data.pii_swap import NAME_LOCALES, Span, clean_spans, swap_text
from nerd.model import _mask
from tqdm import tqdm

PROCESSED = Path.home() / "data" / "ner" / "processed"


def given_names() -> frozenset[str]:
    """Lower-cased given names of every locale the swap draws from."""
    names: set[str] = set()
    for locale in NAME_LOCALES:
        provider = importlib.import_module(f"faker.providers.person.{locale}").Provider
        for attribute in ("first_names", "first_names_male", "first_names_female"):
            names.update(str(n).casefold() for n in getattr(provider, attribute, ()))
    return frozenset(names)


def common_words(texts: list[str], *, min_lower: int = 20) -> frozenset[str]:
    """Ordinary words: written in lower case `min_lower`+ times and mostly in lower case (`will`, not `nick`).

    Counted outside emails and URLs, where a surname is lower case too.
    """
    lower: Counter[str] = Counter()
    capital: Counter[str] = Counter()
    for text in texts:
        for word in re.findall(r"\b[A-Za-z]+\b", _mask(text)):
            (lower if word.islower() else capital)[word.casefold()] += 1
    return frozenset(w for w, n in lower.items() if n >= min_lower and n >= 2 * capital[w])


def swap(*, texts_path: Path, labels_path: Path, out: Path, seed: int) -> None:
    """Write swapped texts for every labelled one."""
    labels = {
        r["doc_id"]: r["spans"]
        for line in labels_path.read_text().split("\n")
        if line.strip() and (r := json.loads(line))
    }
    texts = [
        r for line in texts_path.read_text().split("\n") if line.strip() and (r := json.loads(line))["doc_id"] in labels
    ]
    given, common = given_names(), common_words([r["text"] for r in texts])
    counts: Counter[str] = Counter()
    with out.open("w") as f:
        for row in tqdm(texts, mininterval=30):
            text = row["text"]
            spans = clean_spans(text, [Span(s["start"], s["end"], s["label"]) for s in labels[row["doc_id"]]])
            rng = random.Random(f"{seed}:{row['doc_id']}")
            swapped, moved = swap_text(text, spans, rng=rng, given_names=given, common_words=common)
            counts.update(s.label for s in moved)
            out_spans = [{"start": s.start, "end": s.end, "label": s.label} for s in moved]
            f.write(
                json.dumps({"doc_id": row["doc_id"], "text": swapped, "spans": out_spans}, ensure_ascii=False) + "\n"
            )
    print(f"{len(texts)} texts swapped, spans {dict(counts)} -> {out}")


def bio(*, sources: list[Path], lang: str, corpus: str, out_dir: Path, max_words: int) -> None:
    """Write `<corpus>-<lang>/{train,val}.parquet`."""
    records: dict[str, list[dict]] = {"train": [], "val": []}
    for source in sources:
        for line in source.read_text().split("\n"):
            if not line.strip() or "text" not in (row := json.loads(line)):
                continue
            spans = [Span(s["start"], s["end"], s["label"]) for s in row["spans"]]
            words = words_with_tags(row["text"], spans, per_char=lang == "zho")
            for i, (tokens, tags) in enumerate(rows(words, max_words=max_words)):
                records[split_of(row["doc_id"])].append(
                    {
                        "dataset": f"{corpus}-{lang}",
                        "doc_id": f"{row['doc_id']}:{i}",
                        "md5": hashlib.md5(" ".join(tokens).encode()).hexdigest(),
                        "tokens": tokens,
                        "tags": tags,
                        "language": lang,
                    }
                )
    target = out_dir / f"{corpus}-{lang}"
    target.mkdir(parents=True, exist_ok=True)
    for split, recs in records.items():
        if not recs:
            continue
        pd.DataFrame.from_records(recs).to_parquet(target / f"{split}.parquet", index=False)
    print(f"{lang}: train {len(records['train'])} rows, val {len(records['val'])} rows -> {target}")


def main() -> None:
    """Parse the subcommand and run it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    swap_cmd = commands.add_parser("swap")
    swap_cmd.add_argument("texts", type=Path)
    swap_cmd.add_argument("labels", type=Path)
    swap_cmd.add_argument("--out", type=Path, required=True)
    swap_cmd.add_argument("--seed", type=int, default=1)
    bio_cmd = commands.add_parser("bio")
    bio_cmd.add_argument("sources", type=Path, nargs="+")
    bio_cmd.add_argument("--lang", required=True, help="ISO 639-3, e.g. eng, rus, zho")
    bio_cmd.add_argument("--corpus", default="ragllm")
    bio_cmd.add_argument("--out-dir", type=Path, default=PROCESSED)
    bio_cmd.add_argument("--max-words", type=int, default=300)
    args = parser.parse_args()
    if args.command == "swap":
        swap(texts_path=args.texts, labels_path=args.labels, out=args.out, seed=args.seed)
    else:
        bio(sources=args.sources, lang=args.lang, corpus=args.corpus, out_dir=args.out_dir, max_words=args.max_words)


if __name__ == "__main__":
    main()
