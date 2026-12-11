"""Audit pyparse's email text against each email's own text/plain part.

Ingestion stores `html_to_text(email.html)` and never reads the sender's
`text/plain` sibling, which makes that sibling a free reference rendering of the
same message. Per email this reports:

- glue: words the HTML text fused that the plain part keeps apart
  (`WexleyConfirmation`, `Wexley,Thank`), with the tag boundary that caused it
- recall: share of the plain part's words that survive into the HTML text
- duplication: share of long lines that repeat (nested layout tables)
- residue: invisible padding, mojibake, undecoded entities / quoted-printable, CSS

    uv run --package pyparse python scripts/benchmarks/eval_email_text.py ~/data/google/gmail --sample 3000
"""

import argparse
import json
import random
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pyparse.parsers.email.eml import parse_eml
from pyparse.parsers.text.html import DROP_SUBTREE_TAGS, _drop_subtrees, _parse, html_to_text

WORD_RE = re.compile(r"[^\W\d_]{3,}")
PUNCT_GLUE_RE = re.compile(r"([^\W\d_]{3,})[,.!?:;)]+([^\W\d_]{3,})")
RESIDUE_RES = {
    "invisible_padding": re.compile(r"[​-‏͏­⁠﻿]"),
    "mojibake": re.compile(r"Ã.|â€|�"),
    "undecoded_entity": re.compile(r"&(?:nbsp|amp|lt|gt|quot|#\d+);"),
    "quoted_printable": re.compile(r"=(?:3D|20|\r?\n)"),
    "css_or_markup": re.compile(
        r"\{[^{}]*:[^{}]*;[^{}]*\}|</?(?:div|span|table|td|tr|p|br|a|font|img|style)\b[^>]*>|@media"
    ),
}
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
MIN_REFERENCE_WORDS = 20


def words(text: str) -> list[str]:
    """Lowercased alphabetic words of 3+ letters."""
    return WORD_RE.findall(text.lower())


def find_glue(text: str, reference: str) -> list[tuple[str, str]]:
    """`(left, right)` word pairs fused in `text` that `reference` keeps apart."""
    vocabulary = set(words(reference))
    reference_lower = reference.lower()
    pairs: set[tuple[str, str]] = set()
    for token in set(text.split()):
        lowered = token.lower()
        if "://" in lowered or "@" in lowered or lowered.startswith("www."):
            continue
        for match in PUNCT_GLUE_RE.finditer(lowered):
            left, right = match.groups()
            if left in vocabulary and right in vocabulary and match.group() not in reference_lower:
                pairs.add((left, right))
        for word in words(lowered):
            if word in vocabulary:
                continue
            for cut in range(3, len(word) - 2):
                if word[:cut] in vocabulary and word[cut:] in vocabulary:
                    pairs.add((word[:cut], word[cut:]))
                    break
    return sorted(pairs)


def glue_boundaries(html: str, pairs: list[tuple[str, str]]) -> list[str]:
    """The tag boundary each glued pair straddles, e.g. `</td>` or `<span>`."""
    doc = _parse(html)
    _drop_subtrees(doc, DROP_SUBTREE_TAGS)
    nodes = [node for node in doc.xpath("//text()") if node]
    boundaries: list[str] = []
    for previous, current in zip(nodes, nodes[1:], strict=False):
        if previous[-1:].isspace() or current[:1].isspace():
            continue
        before, after = previous.lower(), current.lower()
        if any(before.rstrip(",.!?:;)").endswith(left) and after.startswith(right) for left, right in pairs):
            tag = current.getparent().tag
            boundaries.append(f"</{tag}>" if current.is_tail else f"<{tag}>")
    return boundaries


def audit(path: Path) -> dict:
    """Score one email; `error` is set when it cannot be parsed."""
    try:
        email = parse_eml(path)
    except Exception as exc:
        return {"file": path.name, "error": type(exc).__name__}
    html, plain = email.html, email.plain or ""
    text = html_to_text(html) if html else ""
    row: dict = {"file": path.name, "has_html": bool(html), "has_plain": bool(plain), "empty": not (text or plain)}
    stored = text or plain
    row["residue"] = [name for name, pattern in RESIDUE_RES.items() if pattern.search(stored)]
    lines = [line for line in stored.splitlines() if len(line) >= 40]
    row["duplicate_ratio"] = 1 - len(set(lines)) / len(lines) if lines else 0.0
    reference_words = set(words(URL_RE.sub(" ", plain)))
    if text and len(reference_words) >= MIN_REFERENCE_WORDS:
        pairs = find_glue(text, plain)
        row["glue"] = ["+".join(pair) for pair in pairs]
        row["boundaries"] = glue_boundaries(html, pairs) if pairs else []
        row["recall"] = len(reference_words & set(words(text))) / len(reference_words)
    return row


def main() -> None:
    """Sample emails, audit them in parallel, print a summary and write per-email rows."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--sample", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, default=Path("eval_email_text.jsonl"))
    args = parser.parse_args()

    paths = sorted(args.directory.glob("*.eml"))
    random.Random(args.seed).shuffle(paths)
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(audit, paths[: args.sample], chunksize=32))
    args.out.write_text("\n".join(json.dumps(row) for row in rows))

    compared = [row for row in rows if "recall" in row]
    glued = [row for row in compared if row["glue"]]
    print(
        f"emails {len(rows)}  errors {sum('error' in r for r in rows)}  empty {sum(r.get('empty', False) for r in rows)}"
    )
    print(f"compared against text/plain: {len(compared)}")
    print(f"  with glued words: {len(glued)} ({len(glued) / max(len(compared), 1):.1%})")
    print(
        f"  recall <0.8: {sum(r['recall'] < 0.8 for r in compared)}   <0.5: {sum(r['recall'] < 0.5 for r in compared)}"
    )
    print(f"duplicate long lines >20%: {sum(r.get('duplicate_ratio', 0) > 0.2 for r in rows)}")
    print("glue boundaries:", Counter(b for r in glued for b in r["boundaries"]).most_common(12))
    print("residue:", Counter(name for r in rows for name in r.get("residue", [])).most_common())
    for label, key, worst in (
        ("most glue", lambda r: len(r["glue"]), glued),
        ("lowest recall", lambda r: -r["recall"], compared),
    ):
        print(f"\n{label}:")
        for row in sorted(worst, key=key, reverse=True)[:8]:
            print(f"  {row['file']}  recall={row['recall']:.2f}  glue={row['glue'][:6]}")


if __name__ == "__main__":
    main()
