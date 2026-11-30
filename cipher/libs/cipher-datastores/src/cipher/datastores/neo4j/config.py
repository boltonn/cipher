from pydantic import BaseModel, Field


class Neo4jConfig(BaseModel):
    """Neo4j connection (`NEO4J__*`), used when `DATASTORE__*` puts a repository on neo4j (docs/graph-analytics.md §6)."""

    uri: str = Field(default="bolt://localhost:7687", description="bolt:// or neo4j:// URI")
    username: str = Field(default="neo4j")
    password: str = Field(..., description="Neo4j password")
    database: str = Field(default="neo4j")

    model_config = {"frozen": True}


def neo4j_driver(config: Neo4jConfig):  # noqa: ANN201 -- the driver type lives in the optional extra
    """An async driver, or an error naming the extra to install."""
    try:
        from neo4j import AsyncGraphDatabase
    except ImportError as exc:
        raise ImportError(
            "Neo4j needs its driver: install `cipher-datastores[neo4j]` "
            "(`uv sync --extra neo4j`, or the backend's `neo4j` extra)"
        ) from exc
    return AsyncGraphDatabase.driver(config.uri, auth=(config.username, config.password))
