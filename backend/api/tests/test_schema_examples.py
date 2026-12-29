"""The example records of the API's own response models."""

import pytest

from cipher.api.routes.files import FileTables, FileText
from cipher.schemas._base.base import BaseModel


@pytest.mark.parametrize("model", [FileText, FileTables], ids=lambda model: model.__name__)
def test_example_is_complete(model: type[BaseModel]) -> None:
    extra = model.model_config.get("json_schema_extra")
    assert isinstance(extra, dict)
    example = extra["example"]
    assert isinstance(example, dict)
    assert set(example) == set(model.model_fields)
    model.model_validate(example)
    schema = model.model_json_schema(mode="serialization")
    assert set(schema["example"]) == set(schema["properties"])
