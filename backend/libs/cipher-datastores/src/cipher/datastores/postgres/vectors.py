"""Nearest-neighbour search on binary-quantized HNSW indexes: pgvector's counterpart to Elasticsearch BBQ.

The HNSW graph indexes `binary_quantize(embedding)::bit(n)` (one bit per dimension, 32x smaller than
the float vectors) and is searched by Hamming distance. A query takes `limit * oversample` candidates
from it, then re-ranks only those by the exact distance on the stored float vectors. The oversample
per embedding kind is `DATASTORE__VECTORS__*` (`cipher.datastores.vector_search`).
"""

from collections.abc import Sequence
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ColumnElement, Index, Select, cast, func, literal, select, text as sa_text
from sqlalchemy.dialects.postgresql import BIT
from sqlalchemy.orm import QueryableAttribute


def quantized_index(name: str, *, column: str, dims: int) -> Index:
    """The binary-quantized HNSW index on `column` (a `vector(dims)`)."""
    return Index(
        name,
        sa_text(f"(binary_quantize({column})::bit({dims})) bit_hamming_ops"),
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
    )


def quantized_index_sql(name: str, *, table: str, column: str, dims: int) -> str:
    """`CREATE INDEX` for `quantized_index`, for migrations and index rebuilds."""
    return (
        f"CREATE INDEX IF NOT EXISTS {name} ON {table} USING hnsw "
        f"((binary_quantize({column})::bit({dims})) bit_hamming_ops) WITH (m = 16, ef_construction = 64)"
    )


def _bits(vector: ColumnElement[Any] | QueryableAttribute[Any], dims: int) -> ColumnElement[Any]:
    return cast(func.binary_quantize(vector), BIT(dims))


def candidates(
    *,
    id_column: QueryableAttribute[Any],
    embedding: QueryableAttribute[Any],
    query: Sequence[float] | ColumnElement[Any] | QueryableAttribute[Any],
    dims: int,
    where: list,
    limit: int,
    oversample: int,
    joins: Sequence[tuple] = (),
) -> Select:
    """Ids of the `limit * oversample` rows nearest `query` by Hamming distance, for an exact re-rank.

    `id_column`, `embedding` and `where` must use their own alias (or the bare table when the outer query
    is not over the same table), since this is a separate subquery. `query` is a vector or a column of
    an enclosing query (a lateral anchor).
    """
    if not isinstance(query, ColumnElement | QueryableAttribute):
        query = cast(literal([float(x) for x in query], Vector(dims)), Vector(dims))
    vector = query
    statement = select(id_column)
    for target, on in joins:
        statement = statement.join(target, on)
    return (
        statement.where(*where, embedding.is_not(None))
        .order_by(_bits(embedding, dims).op("<~>")(_bits(vector, dims)))
        .limit(limit * oversample)
        .correlate_except(id_column.__clause_element__().table)
    )


def candidates_sql(*, table: str, alias: str, column: str, dims: int, scope: str, query_param: str) -> str:
    """`candidates` as raw SQL (a CTE body), for queries written as text; `LIMIT :candidates`."""
    return (
        f"SELECT {alias}.id FROM {table} {alias} WHERE {scope} AND {alias}.{column} IS NOT NULL "
        f"ORDER BY binary_quantize({alias}.{column})::bit({dims}) <~> "
        f"binary_quantize(CAST(:{query_param} AS vector))::bit({dims}) LIMIT :candidates"
    )


def nearest(
    *,
    id_column: QueryableAttribute[Any],
    embedding: QueryableAttribute[Any],
    distance: ColumnElement,
    query: Sequence[float] | ColumnElement[Any] | QueryableAttribute[Any],
    dims: int,
    where: list,
    limit: int,
    oversample: int,
    joins: Sequence[tuple] = (),
) -> Select:
    """Ids of the `limit` rows nearest `query` that pass `where`: a quantized shortlist, re-ranked by `distance`."""
    shortlist = candidates(
        id_column=id_column,
        embedding=embedding,
        query=query,
        dims=dims,
        where=where,
        limit=limit,
        oversample=oversample,
        joins=joins,
    )
    statement = select(id_column)
    for target, on in joins:
        statement = statement.join(target, on)
    return (
        statement.where(*where, id_column.in_(shortlist))
        .order_by(distance, id_column)
        .limit(limit)
        .correlate_except(id_column.__clause_element__().table)
    )
