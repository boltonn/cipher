"""OCR starts no more processes than memory holds."""

import pytest
from pyocr.indra import workers_that_fit


@pytest.mark.parametrize(("cores", "free_gb", "expected"), [(24, 60.0, 24), (24, 12.0, 11), (24, 3.0, 1), (8, None, 8)])
def test_workers_fit_in_free_memory(cores: int, free_gb: float | None, expected: int) -> None:
    assert workers_that_fit(cores=cores, free_gb=free_gb) == expected
