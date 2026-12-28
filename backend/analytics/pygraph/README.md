# pygraph

Whole-graph analytics over an edge list: Leiden communities (two levels), PageRank, betweenness,
coreness, a server-side layout, FastRP embeddings and isolation-forest outlier scores with
plain-language reasons. Pure functions, no database: `cipher graph-analytics` builds the projection,
calls `analyze()` in-process (igraph, CPU) and writes the results to `entity.graph_metrics`. How the
step fits the knowledge graph is in [docs/entities.md](../../docs/entities.md) §4.

```python
from cipher.schemas.graph.analytics import GraphEdge
from pygraph import AnalyzeConfig, analyze

metrics = analyze([GraphEdge(src_id="a", dst_id="b", weight=3)], config=AnalyzeConfig(resolution=1.0))
```

Or as a service: `uv sync --extra fastapi && uv run --no-sync pygraph-api`, then `POST /analyze` with `{"edges": [...], "config": {...}}`.

## The `communication` projection

People and organizations (selectors rolled up to their single owner) joined by `emailed`, plus a
derived **copied together** layer: two recipients of the same email, each email adding
1 / (recipients − 1) to the pair, emails over `--max-recipients` (50) adding nothing. A three-person
thread outweighs an all-staff announcement.

- Communities fit both layers with **multiplex Leiden** (`--copied-together-weight`, 0 = direct email
  only). Betweenness, coreness, layout and embeddings use their sum; PageRank and sent / received stay
  on direct email.
- Left out by default: role mailboxes (`--no-exclude-role-addresses` keeps them), promotion / spam mail,
  rejected matches and provisional entities. Without that, newsletters dominate every centrality score.
- **Fixed groups:** every `analyst_set` group starts Leiden as a fixed membership, so its members always
  share a community (others may join) and a correction survives the next run.

## Per node (`NodeMetrics`)

Community and parent community (two Leiden levels), PageRank, sampled betweenness, coreness, in / out
counts, x / y, outlier score with plain-language reasons (ego-network features + isolation forest over
FastRP embeddings), `is_peripheral`, `fixed_group_id`.

**One-contact nodes.** In a mailbox most addresses only ever wrote to one busy mailbox (`rag`: 3,406 of
4,580 nodes). They are marked `is_peripheral`, left out of Leiden, layout and outlier scoring, take
their contact's community and sit next to it.

Leiden handles millions of edges on CPU in minutes, so this runs on the `cpu` pool.

## Not built

Other projections (`co_mention`, `selector`, full heterogeneous), GNN embeddings (PyG GraphSAGE / HGT)
and embedding-based classifiers, link prediction, cuGraph on the GPU pool, temporal communities, stable
community labels between runs (match by largest overlap), cross-dataset communities.
