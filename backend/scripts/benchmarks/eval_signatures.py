#!/usr/bin/env python3
"""Score `extract-signatures` against the synthetic multilingual set (no DB writes).

Runs the first pass (cues) + LLM read + grounding over every email in `signatures-demo (synthetic)` and
compares with the ground truth in `make_signature_demo_emails.SENDERS`: per language, how
many signed emails yielded the right company first (`found`), a real unit but not the
company first (`partial`), or a wrong / invented organization or an affiliation for a
quiet sender (`wrong`); plus whether deeper units, role, selectors and addresses came through.

Usage:
    uv run python scripts/benchmarks/eval_signatures.py --concurrency 4
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from cipher.api.settings import Settings
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.orchestration.extract_signatures import (
    SignatureReading,
    _llm_reader,
    _sender_label,
    find_candidate,
    ground,
)
from cipher.schemas.content.email import EmailMetadata

sys.path.insert(0, str(Path(__file__).parents[1]))
from make_signature_demo_emails import SENDERS  # noqa: E402

DATASET = "signatures-demo (synthetic)"


def _truth() -> dict[str, tuple[str, str, set[str], str]]:
    """Header name -> (language, company, organization-ish line parts, the title + organization text)."""
    truth = {}
    for lang, (*_, senders) in SENDERS.items():
        for header, _sig, title, org in senders:
            parts = [p.strip() for line in f"{title}\n{org}".split("\n") for p in line.replace(",", "|").split("|")]
            names = [p for p in parts if p and not any(ch.isdigit() for ch in p) and "www." not in p]
            company = [p for line in org.split("\n") for p in line.split("|") if p.strip() in names][-1].strip()
            truth[header] = (lang, company, set(names), f"{title}\n{org}")
    return truth


async def main(concurrency: int) -> None:
    """Score every email in the synthetic dataset and print the per-language table."""
    pg = Settings().postgres
    if pg is None:
        raise SystemExit("Postgres is not configured (POSTGRES__* settings)")
    engine = create_async_engine(f"postgresql+asyncpg://{pg.username}:{pg.password}@{pg.host}:{pg.port}/{pg.database}")
    async with AsyncSession(engine) as session:
        rows = (
            await session.execute(
                select(FileTable.uri, ExtractedTextTable.content, FileTable.metadata_)
                .join(ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id)
                .join(DatasetTable, DatasetTable.id == FileTable.dataset_id)
                .where(DatasetTable.name == DATASET)
            )
        ).all()
    await engine.dispose()

    truth = _truth()
    llm = _llm_reader(None)
    cache: dict[tuple[str, str], SignatureReading] = {}
    stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    examples: dict[str, set] = defaultdict(set)
    semaphore = asyncio.Semaphore(concurrency)

    async def score(uri: str, content: str, metadata: dict) -> None:
        lang = Path(uri).name.split("-")[0]
        sender = EmailMetadata.model_validate(metadata).sent_from
        if sender is None:
            return
        expected = truth.get(sender.name)
        stat = stats[lang]
        stat["signed" if expected else "quiet"] += 1
        block = find_candidate(content, sender_name=sender.name, sender_address=sender.value)
        if block is None:
            return
        stat["candidates"] += 1
        key = (sender.value, block.key)
        if key not in cache:
            async with semaphore:
                cache[key] = await llm(block, _sender_label(sender))
        found = ground(block, cache[key], sender_name=sender.name, sender_address=sender.value)
        if found is None:
            return
        units = tuple(u.text for u in found.units)
        if expected is None or not all(u in expected[3] for u in units):
            stat["wrong"] += 1
            examples[lang].add(("WRONG", sender.name, units))
            return
        if units[0] != expected[1]:
            stat["partial"] += 1
            examples[lang].add(("PARTIAL", sender.name, units))
            return
        stat["found"] += 1
        stat["sub_units"] += len(found.units) > 1
        stat["role"] += bool(found.role)
        stat["selectors"] += bool(found.phones or found.emails or found.websites)
        stat["address"] += bool(found.addresses)
        examples[lang].add((sender.name, tuple(u.text for u in found.units), found.role))

    await asyncio.gather(*(score(uri, content, metadata) for uri, content, metadata in rows))

    print(f"{len(cache)} distinct blocks read")
    print(
        f"{'lang':5} {'cand':>5} {'found':>8} {'partial':>8} {'wrong':>6} {'units>1':>8} {'role':>5} {'sel':>5} {'addr':>5}"
    )
    for lang in SENDERS:
        s = stats[lang]
        print(
            f"{lang:5} {s['candidates']:>5} {s['found']:>3}/{s['signed']:<4} {s['partial']:>8} {s['wrong']:>6} {s['sub_units']:>8} {s['role']:>5} "
            f"{s['selectors']:>5} {s['address']:>5}"
        )
    for lang in SENDERS:
        for example in sorted(examples[lang], key=str):
            print(f"  {lang}: {example}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    asyncio.run(main(args.concurrency))
