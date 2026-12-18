"""Default speed-vs-recall parameters of the nearest-neighbour search functions, on every backend.

Every vector index is quantized: Elasticsearch BBQ, Postgres `binary_quantize` HNSW. A search ranks the
`window` nearest neighbours: it pulls `wanted x oversample` candidates from the small quantized index,
then re-ranks only those on the full float vectors. A larger oversample finds more of the true nearest
neighbours (recall) and takes longer. Measured on the dev data (recall@25 vs exact search):

- Postgres sign-bit codes: images 0.88 at 4x, 0.985 at 20x; faces 1.0 at 20x. Chunks (1.2M, 2026-12-15,
  against a 20k-candidate re-rank): 4x keeps 0.98 of the top 10 and 0.983 of the 500-chunk pool in
  70 ms; 10x keeps 0.99 / 0.999 in 226 ms. Past ~2,000 candidates the HNSW walk slows sharply.
- Elasticsearch BBQ codes are finer, so its rescore oversample is smaller.
"""

WINDOW = 1000
"""Neighbours a similarity search ranks."""
IMAGE_OVERSAMPLE = 20
"""Postgres: candidates per wanted image."""
FACE_OVERSAMPLE = 20
"""Postgres: candidates per wanted face."""
CHUNK_OVERSAMPLE = 4
"""Postgres: candidates per wanted text chunk."""
EXACT_SCAN_LIMIT = 20_000
"""Postgres: a filter leaving at most this many rows ranks them exactly (no index); datasets above it get
their own partial index from `cipher vector-indexes`."""
MAX_SCAN_TUPLES = 100_000
"""Postgres: rows an iterative HNSW scan visits before it gives up."""
RESCORE_OVERSAMPLE = 3.0
"""Elasticsearch: BBQ candidates per wanted hit, rescored on float vectors."""
