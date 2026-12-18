#!/usr/bin/env python3
"""Text search on Postgres vs Elasticsearch: latency, and recall against an exact ranking (docs/search.md).

Both stores answer the same queries through the real repository code (`chunk_retrieval`), in keyword,
semantic and hybrid modes, under five filters: none, one sender, a sender and a recipient on the same
copy, a date range, and a sender plus a date range. The sender, recipient and dates come from the
dataset at run time. Query vectors come from the embedding model once per query, so the timings are the
stores' alone.

Recall@k (semantic) compares each store's top k texts with Postgres forced to rank every row in scope
exactly; for keyword and hybrid the two stores' rankers differ by design, so the table shows how much
their top k agree.

Usage:
    uv run python scripts/benchmarks/bench_chunk_stores.py --dataset-name rag --repeat 5
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.api.settings import settings
from cipher.datastores.elasticsearch.client import get_async_client
from cipher.datastores.elasticsearch.repositories.chunk_retrieval import ElasticsearchChunkRetrievalRepository
from cipher.datastores.postgres import vector_indexes
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.session import get_async_engine
from cipher.schemas.content.search import ChunkFilters, RetrievalMode, RetrievalQuery

QUERIES = (
    "travel plans",
    "flight itinerary",
    "invoice payment due",
    "meeting next week",
    "insurance claim",
    "job interview",
    "doctor appointment",
    "password reset",
    "hotel reservation",
    "bank statement",
    "contract renewal",
    "conference registration",
)
TOP_K = 10

_SENDER_RECIPIENT_SQL = """
WITH headers AS (
    SELECT m.file_id, m.entity_id, m.field_path ~ '^header\\.(from|sender)' AS is_sender
    FROM mention m JOIN file f ON f.id = m.file_id
    WHERE f.dataset_id = :ds AND m.field_path LIKE 'header.%' AND m.entity_id IS NOT NULL
)
SELECT s.entity_id, r.entity_id
FROM headers s JOIN headers r ON r.file_id = s.file_id AND NOT r.is_sender AND r.entity_id <> s.entity_id
WHERE s.is_sender
GROUP BY 1, 2 ORDER BY count(*) DESC LIMIT 1
"""


async def _cases(session: AsyncSession, dataset_id: str) -> dict[str, ChunkFilters]:
    """The five filter cases, with a busy sender/recipient pair and the data's last year of dates."""
    sender, recipient = (await session.execute(text(_SENDER_RECIPIENT_SQL), {"ds": dataset_id})).one()
    last = (
        await session.execute(
            text("SELECT max((metadata->>'date_sent')::timestamptz)::date FROM file WHERE dataset_id = :ds"),
            {"ds": dataset_id},
        )
    ).scalar_one() or date.today()
    start = last - timedelta(days=365)
    scope = [dataset_id]
    return {
        "no filter": ChunkFilters(dataset_ids=scope),
        "sender": ChunkFilters(dataset_ids=scope, sent_from=[sender]),
        "sender + recipient": ChunkFilters(dataset_ids=scope, sent_from=[sender], sent_to=[recipient]),
        "last year": ChunkFilters(dataset_ids=scope, date_from=start, date_to=last),
        "sender + last year": ChunkFilters(dataset_ids=scope, sent_from=[sender], date_from=start, date_to=last),
    }


async def _embeddings() -> dict[str, list[float]]:
    from clir.api.deps import text_embedding_model

    async for model in text_embedding_model():
        return {query: list(await model.infer(text=query, task="retrieval")) for query in QUERIES}
    raise RuntimeError("embedding model unavailable")


def _top_texts(response) -> list[str]:
    return [result.chunks[0].text_id for result in response.data[:TOP_K] if result.chunks]


def _overlap(found: list[str], truth: list[str]) -> float:
    return len(set(found) & set(truth)) / len(truth) if truth else 1.0


def _ms(samples: list[float]) -> str:
    ordered = sorted(samples)
    return f"{statistics.median(ordered):.0f} / {ordered[max(0, round(0.95 * len(ordered)) - 1)]:.0f}"


async def main() -> None:
    """Time every mode x filter on both stores; print a table of p50/p95 ms and recall@k."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-name", default="rag")
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if settings.postgres is None or settings.elasticsearch is None:
        raise SystemExit("set POSTGRES__* and ELASTICSEARCH__* in .env")

    vectors = await _embeddings()
    engine = get_async_engine(settings.postgres)
    async with AsyncSession(engine) as session, get_async_client(settings.elasticsearch) as client:
        dataset_id = (
            await session.execute(text("SELECT id FROM dataset WHERE name = :n"), {"n": args.dataset_name})
        ).scalar_one()
        cases = await _cases(session, dataset_id)
        stores = {
            "postgres": PostgresChunkRetrievalRepository(session=session),
            "elasticsearch": ElasticsearchChunkRetrievalRepository(client=client, session=session),
        }
        exact = PostgresChunkRetrievalRepository(session=session)
        rows = []
        steps = len(RetrievalMode) * len(cases) * len(QUERIES)
        with tqdm(total=steps, desc="Benchmark", unit=" query") as bar:
            for mode in RetrievalMode:
                for case, filters in cases.items():
                    times: dict[str, list[float]] = {name: [] for name in stores}
                    agree: dict[str, list[float]] = {name: [] for name in stores}
                    for query in QUERIES:
                        request = RetrievalQuery(
                            mode=mode, text=query, embedding=vectors[query], filters=filters, limit=TOP_K
                        )
                        tops = {}
                        for name, store in stores.items():
                            await store.search(request)
                            for _ in range(args.repeat):
                                started = time.perf_counter()
                                response = await store.search(request)
                                times[name].append((time.perf_counter() - started) * 1000)
                            tops[name] = _top_texts(response)
                        if mode == RetrievalMode.SEMANTIC:
                            defaults = vector_indexes.vector_path.__kwdefaults__
                            assert defaults is not None
                            saved, defaults["exact_limit"] = defaults["exact_limit"], 10**9
                            try:
                                truth = _top_texts(await exact.search(request))
                            finally:
                                defaults["exact_limit"] = saved
                            for name in stores:
                                agree[name].append(_overlap(tops[name], truth))
                        else:
                            agree["elasticsearch"].append(_overlap(tops["elasticsearch"], tops["postgres"]))
                        await session.rollback()
                        bar.update(1)
                    rows.append((mode.value, case, times, agree))

    print(f"\n{args.dataset_name}: {len(QUERIES)} queries x {args.repeat} runs; top {TOP_K} texts")
    print("| Mode | Filter | Postgres ms p50 / p95 | Elasticsearch ms p50 / p95 | Recall or agreement |")
    print("|---|---|---|---|---|")
    for mode, case, times, agree in rows:
        if mode == RetrievalMode.SEMANTIC.value:
            quality = (
                f"recall@{TOP_K} vs exact: Postgres {statistics.mean(agree['postgres']):.2f}, "
                f"Elasticsearch {statistics.mean(agree['elasticsearch']):.2f}"
            )
        else:
            quality = f"top {TOP_K} agreement {statistics.mean(agree['elasticsearch']):.2f}"
        print(f"| {mode} | {case} | {_ms(times['postgres'])} | {_ms(times['elasticsearch'])} | {quality} |")


if __name__ == "__main__":
    asyncio.run(main())
