#!/usr/bin/env python
"""Suggest context-term weights for a selector pack from a labelled sample.

Offline authoring aid -- NOT imported at runtime. The runtime stays a fast
weighted-lexicon lookup; this script just proposes better weights.

Input CSV columns (header required): ``snippet,selector_type,language,label``
where ``snippet`` is a short window of text around a candidate, ``label`` is
``true`` (a real selector of that type) or ``false`` (a false positive).

For every term already in the pack's ``context.terms.<language>`` it prints the
log-odds of "term present" vs the label, mapped to a weight in [-0.5, 0.5]; it
also lists the highest-signal tokens that are *not* yet in the pack.

Usage:
    python scripts/learn_context_weights.py sample.csv --type phone --lang en
    python scripts/learn_context_weights.py sample.csv --type phone --lang en --write
"""

import argparse
import csv
import json
import math
import re
from collections import Counter
from pathlib import Path

_TOKEN_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
_CJK_RE = re.compile(r"[一-鿿؀-ۿ]{1,4}")
_PACK_DIR = Path(__file__).resolve().parent.parent / "src" / "pyselectors" / "packs" / "data"


def _tokens(text: str) -> set[str]:
    lowered = text.lower()
    return set(_TOKEN_RE.findall(lowered)) | set(_CJK_RE.findall(lowered))


def _weight_from_logodds(pos: int, neg: int, tot_pos: int, tot_neg: int) -> float:
    # add-one smoothed log-odds ratio, squashed into [-0.5, 0.5]
    lo = math.log(((pos + 1) / (tot_pos + 2)) / ((neg + 1) / (tot_neg + 2)))
    return round(max(-0.5, min(0.5, lo / 4)), 2)


def main() -> None:
    """Print suggested context-term weights for one pack and language (and write them with `--write`)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--type", required=True, help="selector_type, e.g. phone")
    ap.add_argument("--lang", required=True, help="ISO-639-1, e.g. en")
    ap.add_argument("--top", type=int, default=15, help="how many new candidate terms to list")
    ap.add_argument("--write", action="store_true", help="rewrite the pack's terms for this language in place")
    args = ap.parse_args()

    rows = [
        r
        for r in csv.DictReader(args.csv.open(encoding="utf-8"))
        if r["selector_type"] == args.type and (not r.get("language") or r["language"] == args.lang)
    ]
    if not rows:
        raise SystemExit(f"no rows for type={args.type} language={args.lang}")

    pos_rows = [r for r in rows if r["label"].strip().lower() in ("true", "1", "yes")]
    neg_rows = [r for r in rows if r not in pos_rows]
    tot_pos, tot_neg = len(pos_rows), len(neg_rows)
    print(f"{len(rows)} rows  ({tot_pos} true / {tot_neg} false)")

    pack_path = _PACK_DIR / f"{args.type}.json"
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    existing = {t.get("term") for t in pack.get("context", {}).get("terms", {}).get(args.lang, []) if t.get("term")}

    pos_tok = Counter(tok for r in pos_rows for tok in _tokens(r["snippet"]))
    neg_tok = Counter(tok for r in neg_rows for tok in _tokens(r["snippet"]))

    print("\n== existing terms ==")
    updated: list[dict] = []
    for term in sorted(existing):
        w = _weight_from_logodds(pos_tok[term], neg_tok[term], tot_pos, tot_neg)
        print(f"  {term:<24} pos={pos_tok[term]:<4} neg={neg_tok[term]:<4} -> weight {w:+.2f}")
        updated.append({"term": term, "weight": w})

    print(f"\n== top {args.top} new candidate terms ==")
    scored = sorted(
        (
            (tok, _weight_from_logodds(pos_tok[tok], neg_tok[tok], tot_pos, tot_neg))
            for tok in pos_tok
            if tok not in existing
        ),
        key=lambda kv: -abs(kv[1]),
    )
    for tok, w in scored[: args.top]:
        print(f"  {tok:<24} pos={pos_tok[tok]:<4} neg={neg_tok[tok]:<4} -> weight {w:+.2f}")
        if abs(w) >= 0.15:
            updated.append({"term": tok, "weight": w})

    if args.write:
        pack.setdefault("context", {}).setdefault("terms", {})[args.lang] = updated
        pack_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {len(updated)} terms to {pack_path}")


if __name__ == "__main__":
    main()
