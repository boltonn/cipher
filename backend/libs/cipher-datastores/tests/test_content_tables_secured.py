"""Every table is secured by row-level security or says why it holds no content from the data."""

import cipher.datastores.postgres.tables  # noqa: F401 -- registers every table on the metadata
from cipher.datastores.postgres.tables.access import NOT_CONTENT, VISIBILITY
from cipher.datastores.postgres.tables.base import Base


def test_every_table_is_secured_or_explained():
    unclassified = set(Base.metadata.tables) - VISIBILITY.keys() - NOT_CONTENT.keys()
    assert not unclassified, (
        f"Add {sorted(unclassified)} to VISIBILITY (tables/access.py) with a migration applying policy_sql, "
        "or to NOT_CONTENT with why it holds nothing from the data."
    )


def test_no_table_is_both():
    assert not VISIBILITY.keys() & NOT_CONTENT.keys()
