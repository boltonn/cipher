import json
from collections.abc import Sequence
from pathlib import Path

from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.common import PaginatedResponse as BasePaginatedResponse


def load_mappings(path: Path) -> dict:
    """Load Elasticsearch index mappings from a JSON file."""
    with open(path) as f:
        return json.load(f)


class PaginatedResponse[T: BaseModel](BasePaginatedResponse):
    data: list[T]


def paginate[T: BaseModel](
    data: Sequence[T | dict],
    total: int,
    page: int,
    limit: int,
    model: type[T] | None = None,
) -> PaginatedResponse[T]:
    """Helper function to create a paginated response with optional model validation."""
    items = [model.model_validate(item) if model is not None and isinstance(item, dict) else item for item in data]
    return PaginatedResponse[T](
        total=total,
        page=page,
        limit=limit,
        data=items,
    )
