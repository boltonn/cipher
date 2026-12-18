import pytest

from cipher.schemas.ingestion.dataset_request import TextEmbeddingParams
from cipher.schemas.ingestion.enrichment import FiletypeSelection

GROUP_OF = {"pdf": "document", "json": "document", "eml": "email", "markdown": "text", "txt": "text"}
DEFAULTS = ("document", "email")


def test_options_replace_then_exclude():
    selection = FiletypeSelection.from_options(
        defaults=DEFAULTS, exclude_filetype_groups=["email"], filetypes=["markdown"]
    )
    assert selection.filetype_groups == ["document"]
    assert selection.groups_to_read(GROUP_OF) == ["document", "text"]
    assert FiletypeSelection.from_options(defaults=DEFAULTS, filetype_groups=["text"]).filetype_groups == ["text"]


@pytest.mark.parametrize(
    "options",
    [
        {"filetype_groups": ["email"], "exclude_filetype_groups": ["email"]},
        {"exclude_filetype_groups": ["image"]},
        {"filetypes": ["json"], "exclude_filetypes": ["json"]},
        {"exclude_filetype_groups": ["document", "email"]},
    ],
)
def test_conflicting_options_raise(options):
    with pytest.raises(ValueError):
        FiletypeSelection.from_options(defaults=DEFAULTS, **options)


@pytest.mark.parametrize(
    ("selection", "message"),
    [
        ({"filetype_groups": ["document"], "filetypes": ["pdf"]}, "already read with the document group"),
        ({"filetype_groups": ["document"], "exclude_filetypes": ["eml"]}, "excluding eml does nothing"),
    ],
)
def test_no_op_filetypes_raise(selection, message):
    with pytest.raises(ValueError, match=message):
        FiletypeSelection(**selection).check(GROUP_OF)


def test_unknown_filetypes_are_returned():
    selection = FiletypeSelection(filetype_groups=["document"], filetypes=["markdwon"], exclude_filetypes=["json"])
    assert selection.check(GROUP_OF) == ["markdwon"]


def test_text_step_params_reject_conflicts():
    assert TextEmbeddingParams(filetypes=["markdown"]).selection().filetypes == ["markdown"]
    with pytest.raises(ValueError, match="both included and excluded"):
        TextEmbeddingParams(filetypes=["txt"], excludeFiletypes=["txt"])
