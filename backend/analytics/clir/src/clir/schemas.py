from pydantic import ConfigDict, Field

from cipher.schemas._base.base import BaseModel


class EmbeddingsRequest(BaseModel):
    text: str = Field(..., description="Text to embed")
    normalized: bool = Field(False, description="Whether to normalize the embedding vector")
    chunk_size: int | None = Field(default=None, description="Chunk size for text splitting")
    chunk_overlap: int = Field(0, description="Chunk overlap for text splitting")
    max_chunks: int = Field(5, description="Maximum number of chunks to generate")
    is_query: bool = Field(True, description="Embed as a search query; False to embed as a document passage")
    average: bool = Field(True, description="Whether to average the embeddings of all chunks")
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "text": "他能在多大程度上对此施加影响是很重要的，因为无论结果如何，他都将难脱干系。",
                    "normalized": False,
                    "chunk_size": None,
                    "chunk_overlap": 0,
                    "max_chunks": 5,
                    "average": True,
                },
                {
                    "text": "how did Alex get to the store",
                    "normalized": True,
                    "chunk_size": 512,
                    "chunk_overlap": 0,
                    "max_chunks": 5,
                    "average": False,
                },
            ]
        }
    )
