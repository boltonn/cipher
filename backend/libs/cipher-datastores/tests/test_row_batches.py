from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.utils import row_batches


def test_batches_stay_under_the_parameter_cap():
    columns = len(EntityMatchTable.__table__.columns)
    rows = [{"a": i, "b": i, "c": i} for i in range(25_000)]
    batches = list(row_batches(EntityMatchTable, rows))
    assert all(len(batch) * columns <= 32_767 for batch in batches)
    assert [row for batch in batches for row in batch] == rows


def test_no_rows_no_batches():
    assert list(row_batches(EntityMatchTable, [])) == []
