# Relevance judgments as training data

**Not built.** Today an analyst can mark a source the chat agent cited as relevant or not relevant
([chat-agent.md](../chat-agent.md) §3). The marks steer the agent's next reply and can tag the relevant
files, then they're gone (browser memory only).

## The idea

Each mark is a *relevance judgment*: a labelled (query, passage, relevant / not relevant) example, the
standard material for improving and measuring search.

- **Measure search.** A growing test set of real queries with known-good and known-bad passages gives
  recall@k / nDCG for keyword vs semantic vs hybrid, and for every change to chunking, embeddings or
  fusion. `scripts/benchmarks/eval_agent.py` could score against it too.
- **Rerank.** Enough judgments train a small reranker over the top ~50 hits (a cross-encoder on CPU, like
  the rest of the API), the cheapest quality gain.
- **Fine-tune embeddings.** Relevant passages are positives; not-relevant ones that ranked high are
  *hard negatives*, the most useful kind for contrastive training.

## What each judgment keeps

The label only means something next to the exact search that produced the passage, not the analyst's
whole question:

| Field | Why |
|---|---|
| `query`, `mode`, filters | the search the passage answered (the agent's words, not the chat message) |
| `question` | the analyst's chat message, for question-level evaluation |
| `chunk_id`, `file_id`, `dataset_id` | the passage; chunk ids are content-keyed, so they survive re-embedding |
| `rank`, `score` | where it ranked, to find hard negatives |
| `is_relevant` | the label |
| `user_id`, `date_created` | who judged it (from the session, never the body) |

## Where it lives

A new `relevance_judgment` table: nothing existing fits, since a tag belongs to a file with no query and
a search record stores a query with no results. One row per (user, query fingerprint, chunk); judging
again replaces the label.

## Before building

Citations would carry `chunkId` (they already do, for the UI) plus the search that returned them
(`searched` + rank), and the chat request would send judgments with that context. The search pages could
collect the same judgments later.
