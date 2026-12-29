"""The example records the docs and the analytic windows show next to each field."""

import pytest

from cipher.schemas._base.base import BaseModel
from cipher.schemas.content.contact import Contact
from cipher.schemas.content.image import Image, ImagePublic
from cipher.schemas.content.layout import PageBlock
from cipher.schemas.content.search import FileSummary
from cipher.schemas.content.translation import FileTranslation
from cipher.schemas.graph.entity import Entity, EntityListItem
from cipher.schemas.graph.entity_relationship import EntityRelationship
from cipher.schemas.graph.event import Event
from cipher.schemas.graph.group import Group
from cipher.schemas.graph.location import Location
from cipher.schemas.graph.mention import Mention
from cipher.schemas.graph.mention_relationship import EmailSignature
from cipher.schemas.graph.organization import Organization
from cipher.schemas.graph.selector import Selector
from cipher.schemas.graph.vehicle import Vehicle
from cipher.schemas.identity.emblem import Emblem, EmblemSuggestion
from cipher.schemas.identity.face import Face, FacePublic
from cipher.schemas.identity.face_match import FaceMatch
from cipher.schemas.identity.identity_document import IdentityDocumentFields
from cipher.schemas.identity.person import Person
from cipher.schemas.ingestion.file import File

MODELS: list[type[BaseModel]] = [
    File,
    PageBlock,
    Mention,
    Entity,
    EntityRelationship,
    EmailSignature,
    Event,
    Image,
    IdentityDocumentFields,
    Emblem,
    EmblemSuggestion,
    Location,
    Face,
    FaceMatch,
    Person,
    FileSummary,
    FileTranslation,
    Contact,
    FacePublic,
    ImagePublic,
    Organization,
    Selector,
    Group,
    Vehicle,
]


def assert_example_is_complete(model: type[BaseModel]) -> None:
    """The model's own example names every field (embeddings aside) and is served with the wire's names."""
    extra = model.model_config.get("json_schema_extra")
    assert isinstance(extra, dict)
    example = extra["example"]
    assert isinstance(example, dict)
    assert set(example) == set(model.model_fields) - {"embedding"}
    model.model_validate(example)
    schema = model.model_json_schema(mode="serialization")
    assert set(schema["example"]) == set(schema["properties"]) - {"embedding"}


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.__name__)
def test_example_is_complete(model: type[BaseModel]) -> None:
    assert_example_is_complete(model)


def test_example_values_are_as_the_api_sends_them() -> None:
    file = File.model_json_schema(mode="serialization")["example"]
    assert file["filetypeGroup"] == "document"
    assert FaceMatch.model_json_schema()["example"]["matchMethod"] == "automaticSimilarity"
    assert Face.model_json_schema()["example"]["landmarks"][0]["label"] == "left_eye"
    assert Emblem.model_json_schema()["example"]["boundingBox"]["width"] == 1.0


def test_a_subclass_with_more_required_fields_keeps_the_example_it_inherits() -> None:
    class Labelled(EntityListItem):
        label: str

    example = Labelled.model_json_schema()["example"]
    assert example["displayName"] == "Greg Wexley"
    assert "label" not in example
