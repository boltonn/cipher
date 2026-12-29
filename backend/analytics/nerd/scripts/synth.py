"""Build nerd training corpora from LLM-labelled real text.

* ``swap`` -- `texts.jsonl` + `labels.jsonl` (``corpus.py``, ``llm_label.py``) -> `swapped.jsonl`: spans cleaned
  (address pieces joined, overlaps resolved), organization labels made consistent (a brand labelled in one
  place is labelled everywhere it stands alone), every person, organization and address replaced by a fake
  of the same shape, emails/URLs blanked, long digit runs randomized (``nerd.data.pii_swap``).
* ``bio`` -- one or more swapped JSONL files of one language -> `<out>/<corpus>-<lang>/{train,val}.parquet`
  in the training repo's row format.

* ``public-orgs`` -- organization names kept real by ``swap --public-orgs``: those in the public corpora, and
  those sent from many domains (brands, publications), so the model keeps learning real names as organizations.

Faker is used offline and outside the project's dependencies::

    uv run --no-sync --offline --with faker python analytics/nerd/scripts/synth.py swap
        ~/data/ner/rag/texts.jsonl ~/data/ner/rag/labels.jsonl --out ~/data/ner/rag/swapped.jsonl
    uv run --no-sync python analytics/nerd/scripts/synth.py bio ~/data/ner/rag/swapped.jsonl --lang eng
"""

import argparse
import functools
import hashlib
import importlib
import json
import random
import re
from collections import Counter
from pathlib import Path

import pandas as pd
from nerd.data.bio_rows import rows, split_of, words_with_tags
from nerd.data.pii_swap import (
    _ORG_KEEP,
    ADDRESS,
    NAME_LOCALES,
    ORG,
    PERSON,
    PLACE,
    PRODUCT,
    Span,
    clean_spans,
    consistent_names,
    corpus_names,
    org_key,
    relabel_orgs,
    swap_text,
)
from nerd.model import _mask
from tqdm import tqdm

from cipher.places.address_spans import LabelledSpan, complete_addresses
from cipher.places.gazetteer import Gazetteer, PlaceKind

PROCESSED = Path.home() / "data" / "ner" / "processed"


def person_provider(locale: str) -> type:
    """Faker's name lists for a locale, else its language's (Faker has no `en_AU` names; it uses `en`)."""
    for name in (locale, locale.split("_")[0]):
        try:
            return importlib.import_module(f"faker.providers.person.{name}").Provider
        except ModuleNotFoundError:
            continue
    raise ModuleNotFoundError(f"Faker has no person names for {locale}")


def labels_fit(text: str, spans: list[Span], *, max_off: float = 0.2) -> bool:
    """Whether `spans` were made on this `text`: inside it and mostly starting and ending at word edges."""

    def on_edges(span: Span) -> bool:
        before = text[span.start - 1] if span.start else " "
        after = text[span.end] if span.end < len(text) else " "
        return not (before.isalnum() and text[span.start].isalnum()) and not (
            after.isalnum() and text[span.end - 1].isalnum()
        )

    if any(span.end > len(text) or span.start >= span.end for span in spans):
        return False
    return sum(not on_edges(span) for span in spans) <= max_off * len(spans)


def given_names() -> frozenset[str]:
    """Lower-cased given names of every locale the swap draws from."""
    names: set[str] = set()
    for locale in NAME_LOCALES:
        provider = person_provider(locale)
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


def corpus_orgs(processed: Path) -> set[str]:
    """`org_key`s of every organization in the public corpora (`ORG` tags; generated corpora skipped)."""
    keys: set[str] = set()
    for path in processed.glob("*/train.parquet"):
        if path.parent.name.startswith(("ragllm", "address")):
            continue
        frame = pd.read_parquet(path, columns=["tokens", "tags"])
        for tokens, tags in zip(frame["tokens"], frame["tags"], strict=True):
            current: list[str] = []
            for token, tag in [*zip(tokens, tags, strict=True), ("", "O")]:
                prefix, _, kind = str(tag).partition("-")
                if kind.upper() == "ORG" and (prefix == "I" and current):
                    current.append(token)
                    continue
                if current:
                    keys.add(org_key(" ".join(current)))
                current = [token] if kind.upper() == "ORG" else []
    return keys


def public_orgs(*, texts_path: Path, labels_path: Path, processed: Path, min_domains: int, out: Path) -> None:
    """Write the `org_key`s kept as real names: in the public corpora, or sent from `min_domains`+ domains."""
    domains = {r["doc_id"]: r.get("sender_domain") for r in _jsonl(texts_path)}
    texts = {r["doc_id"]: r["text"] for r in _jsonl(texts_path)}
    spread: dict[str, set[str]] = {}
    for doc_id, spans in read_spans(labels_path).items():
        for span in spans:
            if span.label == ORG and doc_id in texts and (domain := domains.get(doc_id)):
                spread.setdefault(org_key(texts[doc_id][span.start : span.end]), set()).add(domain)
    from_corpora = corpus_orgs(processed)
    widely_sent = {key for key, seen in spread.items() if len(seen) >= min_domains}
    out.write_text(json.dumps(sorted(from_corpora | widely_sent), ensure_ascii=False))
    print(
        f"{len(from_corpora)} from public corpora + {len(widely_sent - from_corpora)} sent from {min_domains}+ domains -> {out}"
    )


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().split("\n") if line.strip()]


def read_spans(path: Path, *, min_score: float = 0.0) -> dict[str, list[Span]]:
    """`doc_id` -> spans of a labels JSONL (`llm_label.py` / `nerd_label.py`), those scoring below `min_score` dropped."""
    return {
        r["doc_id"]: [Span(s["start"], s["end"], s["label"]) for s in r["spans"] if s.get("score", 1.0) >= min_score]
        for line in path.read_text().split("\n")
        if line.strip() and (r := json.loads(line))
    }


def read_kinds(path: Path | None) -> dict[str, str]:
    """`classify_orgs.py` verdicts as name -> kind."""
    return {r["name"]: r["kind"] for r in _jsonl(path)} if path else {}


def judged_orgs(path: Path | None, *, min_mentions: int = 5) -> frozenset[str]:
    """Names `classify_orgs.py` judged a company's own name, seen at least `min_mentions` times.

    They join the corpus organizations even when every label had them inside a product (`Target Mastercard`),
    so a bare `Mastercard` is labelled too.
    """
    if not path:
        return frozenset()
    return frozenset(
        r["name"]
        for r in _jsonl(path)
        if r["kind"] == "organization" and r.get("mentions", 0) >= min_mentions and "@" not in r["name"]
    )


_LAST_PART = re.compile(r"\s*[,،，]\s*([^,،，]+)$")


@functools.cache
def _is_region(name: str) -> bool:
    """Whether `name` can be a state, province or country (`CA`, `Техас`, `France`)."""
    return any(p.kind in (PlaceKind.ADMIN1, PlaceKind.COUNTRY) for p in _gazetteer().candidates(name))


@functools.cache
def _gazetteer() -> Gazetteer:
    return Gazetteer.load()


def split_regions(text: str, spans: list[Span]) -> list[Span]:
    """`Thistlebury, CA` -> `Thistlebury` and `CA`, as the public corpora label it; addresses stay whole.

    `resolve-locations` reads the state or country beside a city, so the city still resolves to the right one.
    """
    out: list[Span] = []
    for span in spans:
        start, end = span.start, span.end
        while (
            span.label == PLACE
            and (last := _LAST_PART.search(text[start:end]))
            and last.start() > 0
            and _is_region(last.group(1).strip())
        ):
            out.append(Span(start + last.start(1), end, PLACE))
            end = start + last.start()
        out.append(Span(start, end, span.label))
    return sorted(out, key=lambda s: (s.start, s.end))


_SURNAME_FIRST = re.compile(  # `Wexley, Greg`, `Wexley III, Greg T.`
    r"(?<![\w'’.-])([^\W\d_][\w'’-]+)(?: (?:II|III|IV|Jr\.?|Sr\.?))?, {1,2}([^\W\d_][\w'’-]+)(?: [A-Z]\b\.?)?(?![\w'’-])"
)
_LISTED_BEFORE = re.compile(r"(?:;|(?:^|\n)[ \t>*]*(?:To|Cc|Bcc|From|Sent by):)[\s>\"']*$", re.IGNORECASE)
_LISTED_AFTER = re.compile(r"[\"' \t]*[;<\[]")
_GREETINGS = frozenset(
    [
        "thanks",
        "thank",
        "regards",
        "best",
        "sincerely",
        "cheers",
        "love",
        "hi",
        "hello",
        "hey",
        "dear",
        "yours",
        "cordially",
    ]
)


def join_surname_first(text: str, spans: list[Span]) -> list[Span]:
    """`Wexley, Greg` in an address list (`To: Wexley, Greg; Wexley, Zoe`) as one person, never two or half of one."""
    out = list(spans)
    for match in _SURNAME_FIRST.finditer(text):
        surname, given = match.groups()
        listed = _LISTED_AFTER.match(text, match.end()) or _LISTED_BEFORE.search(text[: match.start()][-40:])
        if not listed or not (surname[0].isupper() and given[0].isupper()) or surname.casefold() in _GREETINGS:
            continue
        start, end = match.span()
        inside = [s for s in out if s.start < end and start < s.end]
        if any(s.label != PERSON or s.start < start or s.end > end for s in inside):
            continue
        if not inside and (_is_region(given) or given.casefold() in _ORG_KEEP):
            continue
        out = [s for s in out if s not in inside] + [Span(start, end, PERSON)]
    return sorted(out, key=lambda s: (s.start, s.end))


def consistent(text: str, spans: list[Span], *, orgs: frozenset[str], products: frozenset[str]) -> list[Span]:
    """Products, then organizations, labelled wherever a known name stands alone.

    `City, State` becomes two places and a listed `Surname, First` one person.
    """
    spans = join_surname_first(text, split_regions(text, spans))
    spans = consistent_names(text, spans, label=PRODUCT, corpus=products)
    return consistent_names(text, spans, label=ORG, corpus=orgs)


def whole_addresses(text: str, spans: list[Span]) -> list[Span]:
    """`spans` with every address whole and missed US addresses labelled (`complete_addresses`)."""
    done = complete_addresses(
        text, [LabelledSpan(s.start, s.end, s.label) for s in spans], address=ADDRESS, place=PLACE
    )
    return [Span(s.start, s.end, s.label) for s in done]


def merged(primary: list[Span], extra: list[Span]) -> list[Span]:
    """`primary` plus every `extra` span that overlaps none of them (fills what the first labeller missed)."""
    return primary + [e for e in extra if not any(p.start < e.end and e.start < p.end for p in primary)]


def swap(
    *,
    texts_path: Path,
    labels_path: Path,
    out: Path,
    seed: int,
    extra_path: Path | None,
    extra_min_score: float,
    public_path: Path | None,
    orgs_out: Path | None = None,
    kinds_path: Path | None = None,
    products_out: Path | None = None,
    max_stale: float = 0.05,
) -> None:
    """Write swapped texts for every labelled one, and the corpus-wide organization and product names.

    Texts whose labels don't fit them (re-extracted since labelling) are left out; more than `max_stale` of them
    stops the run, since the labels would land on the wrong words.

    With `kinds_path` (`classify_orgs.py`), organization spans become products, people or places, or are dropped,
    before anything else; products keep their real names. Addresses are made whole and missed US ones labelled
    (`whole_addresses`) before the swap, so no real address is left in the text unlabelled.
    """
    kinds = read_kinds(kinds_path)
    labels = read_spans(labels_path)
    extra = read_spans(extra_path, min_score=extra_min_score) if extra_path else {}
    public = frozenset(json.loads(public_path.read_text())) if public_path else frozenset()
    texts = [
        r for line in texts_path.read_text().split("\n") if line.strip() and (r := json.loads(line))["doc_id"] in labels
    ]
    stale = {r["doc_id"] for r in texts if not labels_fit(r["text"], labels[r["doc_id"]])}
    if len(stale) > max_stale * len(texts):
        raise SystemExit(
            f"{len(stale)} of {len(texts)} texts are not the text {labels_path.name} labelled (labels off word"
            f" boundaries or past the end, e.g. {next(iter(stale))}): export the texts the labels were made from"
        )
    texts = [r for r in texts if r["doc_id"] not in stale]
    print(f"{len(stale)} texts left out: their labels don't fit the text")
    given, common = given_names(), common_words([r["text"] for r in texts])
    labelled = [
        (
            r["text"],
            whole_addresses(
                r["text"],
                relabel_orgs(
                    r["text"],
                    clean_spans(r["text"], merged(labels[r["doc_id"]], extra.get(r["doc_id"], []))),
                    kinds=kinds,
                ),
            ),
        )
        for r in texts
    ]
    orgs = corpus_names(labelled, common_words=common) | {
        n for n in judged_orgs(kinds_path) if n.casefold() not in common
    }
    products = corpus_names(labelled, common_words=common, label=PRODUCT, min_labelled=5)
    if orgs_out:
        orgs_out.write_text(json.dumps(sorted(orgs), ensure_ascii=False, indent=0))
    if products_out:
        products_out.write_text(json.dumps(sorted(products), ensure_ascii=False, indent=0))
    counts: Counter[str] = Counter()
    added = 0
    with out.open("w") as f:
        for row, (text, found) in tqdm(zip(texts, labelled, strict=True), total=len(texts), mininterval=30):
            spans = clean_spans(text, consistent(text, found, orgs=orgs, products=products))
            added += len(spans) - len(found)
            rng = random.Random(f"{seed}:{row['doc_id']}")
            swapped, moved = swap_text(text, spans, rng=rng, given_names=given, common_words=common, public_orgs=public)
            moved = [s for s in moved if swapped[s.start : s.end].strip()]
            counts.update(s.label for s in moved)
            out_spans = [{"start": s.start, "end": s.end, "label": s.label} for s in moved]
            f.write(
                json.dumps({"doc_id": row["doc_id"], "text": swapped, "spans": out_spans}, ensure_ascii=False) + "\n"
            )
    print(
        f"{len(texts)} texts swapped, spans {dict(counts)} ({added} spans made consistent, {len(orgs)} organization"
        f" and {len(products)} product names) -> {out}"
    )


def bio(
    *,
    sources: list[Path],
    lang: str,
    corpus: str,
    out_dir: Path,
    max_words: int,
    orgs_path: Path | None = None,
    products_path: Path | None = None,
    kinds_path: Path | None = None,
) -> None:
    """Write `<corpus>-<lang>/{train,val}.parquet`, labels made consistent (`swap --orgs-out/--products-out`).

    With `kinds_path`, organization spans are first relabelled as in `swap` (for rows swapped without it).
    """
    orgs = frozenset(json.loads(orgs_path.read_text())) if orgs_path else frozenset()
    products = frozenset(json.loads(products_path.read_text())) if products_path else frozenset()
    kinds = read_kinds(kinds_path)
    records: dict[str, list[dict]] = {"train": [], "val": []}
    for source in sources:
        for line in source.read_text().split("\n"):
            if not line.strip() or "text" not in (row := json.loads(line)):
                continue
            spans = [Span(s["start"], s["end"], s["label"]) for s in row["spans"]]
            spans = consistent(row["text"], relabel_orgs(row["text"], spans, kinds=kinds), orgs=orgs, products=products)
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
    swap_cmd.add_argument("--extra-labels", type=Path, help="a second labeller's spans, added where the first has none")
    swap_cmd.add_argument("--extra-min-score", type=float, default=0.9)
    swap_cmd.add_argument("--public-orgs", type=Path, help="`public-orgs` output: organizations kept as real names")
    swap_cmd.add_argument(
        "--orgs-out", type=Path, help="write the corpus-wide organization names here (for bio --orgs)"
    )
    swap_cmd.add_argument("--products-out", type=Path, help="write the corpus-wide product names (for bio --products)")
    swap_cmd.add_argument("--org-kinds", type=Path, help="`classify_orgs.py` verdicts: relabel organization spans")
    orgs_cmd = commands.add_parser("public-orgs")
    orgs_cmd.add_argument("texts", type=Path)
    orgs_cmd.add_argument("labels", type=Path)
    orgs_cmd.add_argument("--out", type=Path, required=True)
    orgs_cmd.add_argument("--processed", type=Path, default=PROCESSED)
    orgs_cmd.add_argument("--min-domains", type=int, default=8)
    bio_cmd = commands.add_parser("bio")
    bio_cmd.add_argument("sources", type=Path, nargs="+")
    bio_cmd.add_argument("--lang", required=True, help="ISO 639-3, e.g. eng, rus, zho")
    bio_cmd.add_argument("--corpus", default="ragllm")
    bio_cmd.add_argument("--out-dir", type=Path, default=PROCESSED)
    bio_cmd.add_argument("--max-words", type=int, default=300)
    bio_cmd.add_argument("--orgs", type=Path, help="`swap --orgs-out` names, labelled wherever they stand alone")
    bio_cmd.add_argument(
        "--products", type=Path, help="`swap --products-out` names, labelled wherever they stand alone"
    )
    bio_cmd.add_argument("--org-kinds", type=Path, help="`classify_orgs.py` verdicts: relabel organization spans")
    args = parser.parse_args()
    if args.command == "swap":
        swap(
            texts_path=args.texts,
            labels_path=args.labels,
            out=args.out,
            seed=args.seed,
            extra_path=args.extra_labels,
            extra_min_score=args.extra_min_score,
            public_path=args.public_orgs,
            orgs_out=args.orgs_out,
            kinds_path=args.org_kinds,
            products_out=args.products_out,
        )
    elif args.command == "public-orgs":
        public_orgs(
            texts_path=args.texts,
            labels_path=args.labels,
            processed=args.processed,
            min_domains=args.min_domains,
            out=args.out,
        )
    else:
        bio(
            sources=args.sources,
            lang=args.lang,
            corpus=args.corpus,
            out_dir=args.out_dir,
            max_words=args.max_words,
            orgs_path=args.orgs,
            products_path=args.products,
            kinds_path=args.org_kinds,
        )


if __name__ == "__main__":
    main()
