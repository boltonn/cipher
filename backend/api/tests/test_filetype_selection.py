import pytest
from fastapi import HTTPException

from cipher.api.services.filetype_selection import check_filetype_selections, registry_groups


def test_registry_groups_names_filetypes():
    assert registry_groups()["markdown"] == "text"


@pytest.mark.parametrize(
    "parameters",
    [{"filetypes": ["markdwon"]}, {"filetypeGroups": ["documents"]}, {"filetypes": ["pdf"]}],
)
def test_bad_selection_is_refused(parameters):
    with pytest.raises(HTTPException) as caught:
        check_filetype_selections([("text_extraction", parameters)])
    assert caught.value.status_code == 422


def test_good_selection_passes():
    check_filetype_selections(
        [("text_extraction", {"filetypes": ["markdown"], "excludeFiletypes": ["json"]}), ("ocr", {})]
    )
