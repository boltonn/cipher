import pytest

from cipher.schemas.ingestion.dataset_request import TextEmbeddingParams
from cipher.schemas.ingestion.enrichment import FiletypeSelection

GROUP_OF = {
    "pdf": "document",
    "json": "document",
    "eml": "email",
    "outlook": "email",
    "markdown": "text",
    "txt": "text",
    "jpeg": "image",
    "gif": "image",
}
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


def _read(*groups: str, only: tuple[str, ...] = (), skip: tuple[str, ...] = ()) -> FiletypeSelection:
    return FiletypeSelection(filetype_groups=list(groups), filetypes=list(only), exclude_filetypes=list(skip))


def _narrowed(selection: FiletypeSelection, before: FiletypeSelection | None, **options) -> FiletypeSelection | None:
    return selection.narrowed_by(before, group_of=GROUP_OF, **options)


def test_a_plan_filter_leaves_only_the_files_it_names():
    texts = _read("document", "email", "image")
    assert _narrowed(texts, _read("email")) == _read("email")
    assert _narrowed(texts, _read("email", skip=("outlook",))) == _read("email", skip=("outlook",))
    assert _narrowed(texts, _read(only=("pdf",))) == _read(only=("pdf",))
    assert _narrowed(_read(only=("pdf", "jpeg")), _read("image")) == _read(only=("jpeg",))
    assert _narrowed(_read("image"), _read("email")) is None


def test_files_an_earlier_step_never_reads_are_not_left_out_by_it():
    """Text extraction reads no images, yet the text OCR finds in them is embedded."""
    texts = _read("document", "email", "image")
    assert _narrowed(texts, _read("email"), offered=DEFAULTS) == _read("email", "image")
    assert _narrowed(texts, _read("document", "email", skip=("json",)), offered=DEFAULTS) == _read(
        "document", "email", "image", skip=("json",)
    )
    assert _narrowed(texts, None, offered=DEFAULTS) == _read("image")


def test_an_earlier_step_adds_no_files():
    assert _narrowed(_read("email"), _read("document", "email", only=("markdown",)), offered=DEFAULTS) == _read("email")


def test_two_runs_read_what_either_was_set_to():
    joined = _read("document", skip=("json",)).joined_with(_read("email", only=("json",)), group_of=GROUP_OF)
    assert joined == _read("document", "email")
    skips = _read("document", skip=("json",)).joined_with(_read("document", skip=("json", "pdf")), group_of=GROUP_OF)
    assert skips == _read("document", skip=("json",))


def test_a_step_that_reads_certain_files_can_read_fewer_but_no_others():
    scans = _read(only=("pdf", "jpeg", "gif"))
    assert scans.limited_to() == scans
    assert scans.limited_to(["pdf"]) == scans.limited_to(without=["jpeg", "gif"]) == _read(only=("pdf",))
    assert _read("image").limited_to(without=["gif"]) == _read("image", skip=("gif",))
    assert scans.check_reads(["pdf", "unheard-of"], group_of=GROUP_OF) == ["unheard-of"]
    with pytest.raises(ValueError, match="can't read eml"):
        scans.check_reads(["pdf", "eml"], group_of=GROUP_OF)
    with pytest.raises(ValueError):
        scans.limited_to(without=["pdf", "jpeg", "gif"])
