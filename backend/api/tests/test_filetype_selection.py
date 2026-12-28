import pytest
from fastapi import HTTPException

from cipher.api.services.filetype_selection import check_filetype_selections, registry_groups
from cipher.schemas.ingestion.enrichment import FiletypeSelection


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
        [
            ("text_extraction", {"filetypes": ["markdown"], "excludeFiletypes": ["json"]}),
            ("ocr", {"filetypes": ["pdf", "jpeg"]}),
            ("face_detection", {"excludeFiletypes": ["gif"]}),
        ],
        plan_selection=FiletypeSelection(filetype_groups=["document", "image"]),
    )


@pytest.mark.parametrize(
    ("step", "parameters", "message"),
    [
        ("ocr", {"filetypes": ["eml"]}, "can't read eml"),
        ("face_detection", {"excludeFiletypes": ["pdf"]}, "can't read pdf"),
        ("ocr", {"filetypes": ["pdff"]}, "unknown filetype"),
    ],
)
def test_a_step_is_not_offered_files_it_cannot_read(step, parameters, message):
    with pytest.raises(HTTPException, match=message):
        check_filetype_selections([(step, parameters)])


def test_an_unknown_group_in_a_plan_filter_is_refused():
    with pytest.raises(HTTPException, match="unknown filetype group"):
        check_filetype_selections([], plan_selection=FiletypeSelection(filetype_groups=["images"]))
