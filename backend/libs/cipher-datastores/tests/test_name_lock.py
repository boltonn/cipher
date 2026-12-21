import pytest

from cipher.datastores.postgres.repositories.display_name import is_name_locked
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.schemas.graph.ontology import EntityType


@pytest.mark.parametrize(
    ("display_name", "is_verified", "is_display_name_set", "locked"),
    [
        ("Greg Wexley", True, False, True),
        ("Greg Wexley", False, True, True),
        ("Greg Wexley", False, False, False),
        (None, True, False, False),
        (None, False, True, False),
    ],
)
def test_only_a_present_name_can_be_locked(
    display_name: str | None, is_verified: bool, is_display_name_set: bool, locked: bool
):
    entity = EntityTable(
        entity_type=EntityType.PERSON,
        display_name=display_name,
        is_verified=is_verified,
        is_display_name_set=is_display_name_set,
    )
    assert is_name_locked(entity) is locked
