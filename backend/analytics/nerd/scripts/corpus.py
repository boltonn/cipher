"""Training texts for nerd from a dataset: every distinct text, near-duplicates capped, gold texts left out.

Newsletters and notifications repeat one template thousands of times; past ``--per-template`` copies a
template adds nothing but weight, so texts are clustered by SimHash over word trigrams (digits folded)
and each cluster keeps its first few. Texts of the gold sample dataset (``gold.py``), and their
near-duplicates, are left out so the gold score stays a fair test.

    uv run --no-sync python analytics/nerd/scripts/corpus.py --dataset rag --out ~/data/ner/rag/texts.jsonl

``--eml-dir`` reads a public email corpus from disk instead (EDRM Enron, ``*/native_*/*.eml``): ``--sample``
bodies in a fixed shuffled order, each named by its file stem, ``--exclude`` stems left out (an eval set's)::

    uv run --no-sync python analytics/nerd/scripts/corpus.py --eml-dir ~/data/enron --sample 6000 \
        --exclude ~/data/ner/enron9/eval_docs.txt --out ~/data/ner/enron9/texts.jsonl
"""

import argparse
import asyncio
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
from sqlalchemy import text as sql

from cipher.orchestration.session import get_session_context

_WORD = re.compile(r"[^\W\d_]+|\d+")
_BANDS = 4

_GOLD_SQL = "select f.text_id from file f join dataset d on d.id = f.dataset_id where d.name = :dataset"

_TEXTS_SQL = """
select distinct on (t.id) f.id, t.id, t.content,
  (select lower(split_part(m.surface_text, '@', 2)) from mention m
   where m.file_id = f.id and m.field_path = 'header.from' and m.surface_text like '%@%' limit 1)
from extracted_text t
join file f on f.text_id = t.id join dataset d on d.id = f.dataset_id
where d.name = :dataset and length(t.content) between :min_chars and :max_chars
order by t.id, f.id
"""


def simhash(text: str) -> int:
    """64-bit SimHash of the text's word trigrams, digits folded to `0`."""
    words = [w if not w.isdigit() else "0" for w in _WORD.findall(text.lower())]
    grams = [" ".join(words[i : i + 3]) for i in range(max(len(words) - 2, 1))]
    digests = b"".join(hashlib.blake2b(g.encode(), digest_size=8).digest() for g in grams)
    bits = np.unpackbits(np.frombuffer(digests, dtype=np.uint8).reshape(len(grams), 8), axis=1)
    majority = bits.sum(axis=0) * 2 > len(grams)
    return int.from_bytes(np.packbits(majority).tobytes(), "big")


class Clusters:
    """Near-duplicate clusters: SimHashes within 3 bits share one, found through 4 exact 16-bit bands."""

    def __init__(self) -> None:
        self.bands: list[dict[int, list[int]]] = [{} for _ in range(_BANDS)]
        self.hashes: list[int] = []

    def assign(self, h: int) -> int:
        """The cluster of `h`, a new one when no earlier hash is within 3 bits."""
        for band in range(_BANDS):
            for cluster in self.bands[band].get(h >> (16 * band) & 0xFFFF, []):
                if (self.hashes[cluster] ^ h).bit_count() <= 3:
                    return cluster
        cluster = len(self.hashes)
        self.hashes.append(h)
        for band in range(_BANDS):
            self.bands[band].setdefault(h >> (16 * band) & 0xFFFF, []).append(cluster)
        return cluster


async def export(*, dataset: str, out: Path, per_template: int, gold_dataset: str) -> None:
    """Write `{doc_id, text, sender_domain}` rows for training (the domain feeds `synth.py public-orgs`)."""
    async with get_session_context() as session:
        gold_ids = set((await session.execute(sql(_GOLD_SQL), {"dataset": gold_dataset})).scalars())
        rows = (await session.execute(sql(_TEXTS_SQL), {"dataset": dataset, "min_chars": 40, "max_chars": 60000})).all()
    clusters = Clusters()
    gold_clusters = {clusters.assign(simhash(content)) for _, text_id, content, _ in rows if text_id in gold_ids}
    kept: Counter[int] = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with out.open("w") as f:
        for file_id, text_id, content, sender_domain in rows:
            cluster = clusters.assign(simhash(content))
            if text_id in gold_ids or cluster in gold_clusters or kept[cluster] >= per_template:
                continue
            kept[cluster] += 1
            row = {"doc_id": file_id, "text": content, "sender_domain": sender_domain}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            written += 1
    print(f"{len(rows)} texts, {len(clusters.hashes)} templates, {len(gold_ids)} gold left out -> {written} -> {out}")


def export_eml(*, eml_dir: Path, out: Path, sample: int, per_template: int, exclude: set[str]) -> None:
    """Write `{doc_id, text, sender_domain}` rows from `.eml` bodies, near-duplicates capped like `export`."""
    from insert_fakes import email_body

    paths = sorted(eml_dir.glob("*/native_*/*.eml"), key=lambda p: hashlib.md5(p.name.encode()).hexdigest())
    clusters = Clusters()
    kept: Counter[int] = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with out.open("w") as f:
        for path in paths:
            if written >= sample:
                break
            body = None if path.stem in exclude else email_body(path, min_chars=200, max_chars=6000)
            if body is None:
                continue
            cluster = clusters.assign(simhash(body))
            if kept[cluster] >= per_template:
                continue
            kept[cluster] += 1
            f.write(json.dumps({"doc_id": path.stem, "text": body, "sender_domain": None}, ensure_ascii=False) + "\n")
            written += 1
    print(f"{written} emails ({len(exclude)} excluded stems) -> {out}")


def main() -> None:
    """Parse arguments and export."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dataset")
    source.add_argument("--eml-dir", type=Path, help="public .eml corpus on disk (EDRM layout) instead of a dataset")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--per-template", type=int, default=3)
    parser.add_argument("--gold-dataset", default="nerd-gold", help="Sample dataset whose texts are never trained on")
    parser.add_argument("--sample", type=int, default=6000, help="with --eml-dir: emails to write")
    parser.add_argument("--exclude", type=Path, help="with --eml-dir: file of stems to leave out, one per line")
    args = parser.parse_args()
    if args.eml_dir:
        exclude = set(args.exclude.read_text().split()) if args.exclude else set()
        export_eml(
            eml_dir=args.eml_dir, out=args.out, sample=args.sample, per_template=args.per_template, exclude=exclude
        )
        return
    asyncio.run(
        export(dataset=args.dataset, out=args.out, per_template=args.per_template, gold_dataset=args.gold_dataset)
    )


if __name__ == "__main__":
    main()
