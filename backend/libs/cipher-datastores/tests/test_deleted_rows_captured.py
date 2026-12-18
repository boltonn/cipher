"""Every index built straight from one table's rows has that table's deletes captured for the write-through."""

import re

from cipher.datastores.elasticsearch.projections import PROJECTIONS
from cipher.datastores.postgres.deletions import CAPTURED_DELETES

_ROWS_OF_TABLE = re.compile(r'^SELECT (\w+) FROM "?(\w+)"?$')


def test_every_row_index_captures_its_table_deletes():
    keyed = {
        match.group(2): match.group(1)
        for projection in PROJECTIONS.values()
        if (match := _ROWS_OF_TABLE.match(projection.all_ids_sql.strip()))
    }
    assert keyed == CAPTURED_DELETES
