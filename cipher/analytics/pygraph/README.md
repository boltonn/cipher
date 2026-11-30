# pygraph

Whole-graph analytics over an edge list: Leiden communities (two levels), PageRank, betweenness,
coreness, a server-side layout, FastRP embeddings and isolation-forest outlier scores with
plain-language reasons. No database access: `cipher graph-analytics` builds the projection,
calls `analyze()` in-process and writes the results back.

Design: [`docs/graph-analytics.md`](../../docs/graph-analytics.md).

## Use

```python
from cipher.schemas.graph.analytics import GraphEdge
from pygraph import AnalyzeConfig, analyze

metrics = analyze([GraphEdge(src_id="a", dst_id="b", weight=3)], config=AnalyzeConfig(resolution=1.0))
```

Or as a service: `make install && make start`, then `POST /analyze` with `{"edges": [...], "config": {...}}`.
