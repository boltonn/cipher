import asyncio
import contextlib
from pathlib import Path

import numpy as np
import pandas as pd
from clir.utils.embedding import normalize
from loguru import logger
from tqdm import tqdm

from rogue.datastores.elasticsearch.client import get_client
from rogue.datastores.elasticsearch.config import ElasticsearchConfig
from rogue.datastores.elasticsearch.repositories.message import (
    ElasticsearchMessageRepository,
)
from rogue.schemas.message import ConversationChunk

path = Path.home() / "data" / "mobile" / "chunks_256.parquet"
df = pd.read_parquet(path)


records = df.to_dict(orient="records")

# NOTE: There is comething weird with floating point precision
# where it can be close to normalized but not exactly, which causes Elasticsearch to reject the vectors.
chunks: list[ConversationChunk] = []
for record in tqdm(records):
    chunk = ConversationChunk(
        embedding=normalize(np.array(record["embedding"])).tolist(),
        messages=list(record["messages"]),
    )
    chunks.append(chunk)

embedding = chunks[0].embedding

magnitudes = np.linalg.norm(embedding, axis=-1)
is_valid_for_es = np.allclose(magnitudes, 1.0, atol=1e-4)

config = ElasticsearchConfig(
    host="localhost",
    port=9200,
    username="elastic",
    password="elastic",
)
client = get_client(config)


async def load():
    """Load records into Elasticsearch."""
    # Use 'async with' to ensure the session and connector are closed properly
    async with get_client(config, request_timeout=-1) as client:
        repo = ElasticsearchMessageRepository(client=client)

        try:
            logger.debug("Cleaning up old index...")
            await repo.delete_index()

            logger.debug("Creating index...")
            await repo.create_index()

            logger.debug(f"Indexing {len(chunks)} chunks...")
            indexed, failed = await repo.bulk_index(chunks=chunks, batch_size=100)

            ######  KEEP FOR DEBUGGING ERRORS ######
            # for chunk in tqdm(chunks, desc="Indexing to Elasticsearch", unit="chunk"):
            #     document = chunk.model_dump(exclude={"id"}, mode="json")

            #     resp = await repo.client.index(
            #         index=repo.index,
            #         id=str(chunk.id),
            #         document=document,
            #         refresh=True,  # Refresh immediately so we see the state
            #     )

            # logger.debug(f"Done! Indexed: {indexed}, Failed: {failed}")

        except Exception as e:
            logger.exception(f"Critical failure during load: {e}")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(load())
