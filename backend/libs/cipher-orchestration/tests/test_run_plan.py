"""Run-plan steps must be real `cipher` commands, with pools and waits that match how they run."""

import inspect
import json
from types import SimpleNamespace

import pytest

from cipher.orchestration.cli import app
from cipher.schemas.ingestion.enrichment import (
    READABLE_FILES,
    EnrichmentType,
    FiletypeSelection,
    resolve_enrichment_order,
)
from cipher.schemas.ingestion.run_plan import (
    STAGING_RUN,
    STEP_COMMANDS,
    PlanRun,
    PlanStep,
    RunService,
    RunStatus,
    StagingParams,
    StepPool,
    plan_outlook,
    plan_step_rows,
    step_command,
    step_dependencies,
    step_files,
    step_requirements,
    with_files,
)

COMMANDS = {info.name: info.callback for info in app.registered_commands if info.callback}


@pytest.mark.parametrize("step_type", list(STEP_COMMANDS))
def test_step_command_exists(step_type):
    assert STEP_COMMANDS[step_type] in COMMANDS


def test_staging_params_match_load_files():
    signature = inspect.signature(COMMANDS["load-files"])
    for name, field in StagingParams.model_fields.items():
        assert name in signature.parameters
        if name != "uri":
            cli_default = signature.parameters[name].default
            expected = [] if cli_default is None and field.annotation == list[str] else cli_default
            assert field.get_default(call_default_factory=True) == expected


def test_staging_command():
    args = step_command(STAGING_RUN, {"uri": "s3://b/dump/", "exclude": ["*.tmp"]}, dataset_id="d1")
    assert args == ["load-files", "s3://b/dump/", "--dataset-id", "d1", "--exclude", "*.tmp"]


def test_filetype_options_become_repeated_flags():
    args = step_command(
        "text_extraction",
        {"filetypeGroups": ["document"], "filetypes": ["markdown", "txt"], "excludeFiletypes": ["json"]},
        dataset_id="d1",
    )
    assert args[args.index("--filetype-group") :] == [
        "--filetype-group",
        "document",
        "--filetype",
        "markdown",
        "--filetype",
        "txt",
        "--exclude-filetype",
        "json",
    ]


def test_requirements_follow_parameters():
    assert step_requirements("entity_extraction", {}).pool is StepPool.GPU
    llm = step_requirements("entity_extraction", {"extractor": "llm"})
    assert (llm.pool, llm.services) == (StepPool.CPU, [RunService.LLM])
    gated = step_requirements("event_extraction", {"llm": True})
    assert (gated.pool, gated.services) == (StepPool.GPU, [RunService.LLM])
    assert step_requirements("event_extraction", {}).pool is StepPool.CPU
    assert step_requirements("emblem_detection", {}).services == [RunService.LLM]
    assert step_requirements("emblem_detection", {"read": False}).services == []
    assert step_requirements("staging", {"uri": "/x"}).is_dataset_wide
    assert not step_requirements("text_embedding", {}).is_dataset_wide


def test_dependencies_within_plan():
    planned = {"staging", "archive_extraction", "text_extraction", "entity_extraction", "entity_resolution"}
    assert step_dependencies("staging", planned) == []
    assert step_dependencies("text_extraction", planned) == ["archive_extraction", "staging"]
    assert step_dependencies("entity_extraction", planned) == ["archive_extraction", "staging", "text_extraction"]
    assert "entity_extraction" in step_dependencies("entity_resolution", planned)
    assert step_dependencies("image_embedding", {"image_embedding"}) == []


def test_steps_wait_for_the_files_attached_to_emails():
    for step in ("face_detection", "contact_extraction", "exif_location"):
        assert "text_extraction" in step_dependencies(step, {step, "text_extraction"})
        assert "text_extraction" not in resolve_enrichment_order([EnrichmentType(step)])


def test_image_steps_run_after_image_extraction_only_when_both_are_planned():
    assert step_dependencies("face_detection", {"face_detection", "image_extraction"}) == ["image_extraction"]
    assert "image_extraction" not in resolve_enrichment_order([EnrichmentType.FACE_DETECTION])


def test_ocr_reads_photos_and_its_text_is_read_by_the_steps_after_it():
    """OCR picks its photos by their embeddings; a step that starts before OCR ends misses the text of scans."""
    planned = {"text_extraction", "image_embedding", "ocr", "text_embedding", "entity_extraction", "face_detection"}
    assert "image_embedding" in step_dependencies("ocr", planned)
    for step in ("text_embedding", "entity_extraction"):
        assert "ocr" in step_dependencies(step, planned)
    assert "ocr" not in step_dependencies("face_detection", planned)
    assert "image_embedding" not in resolve_enrichment_order([EnrichmentType.OCR])


def test_identity_documents_wait_for_ocr_only_when_it_is_planned():
    assert step_dependencies("identity_document", {"identity_document", "image_embedding"}) == ["image_embedding"]
    assert step_dependencies("identity_document", {"identity_document", "image_embedding", "ocr"}) == [
        "image_embedding",
        "ocr",
    ]


def test_who_emailed_whom_needs_addresses_but_no_names():
    planned = {"relationship_extraction", "selector_extraction", "entity_extraction"}
    assert step_dependencies("relationship_extraction", planned) == ["selector_extraction"]


def test_a_text_step_waits_for_ocr_only_if_it_reads_pdfs_or_images():
    def waits(step: str, **options) -> bool:
        return "ocr" in step_dependencies(step, {"ocr", step}, options)

    assert waits("entity_extraction")
    assert waits("entity_extraction", filetypeGroups=["document"])
    assert waits("entity_extraction", filetypeGroups=["email"], filetypes=["png"])
    assert not waits("entity_extraction", filetypeGroups=["email"])
    assert not waits("entity_extraction", filetypeGroups=["document"], excludeFiletypes=["pdf"])
    assert waits("event_extraction", llm=True, docs=True)
    assert not waits("event_extraction", llm=True)
    entities = PlanStep(step_type="entity_extraction", parameters={"filetypeGroups": ["email"]})
    rows = plan_step_rows([PlanStep(step_type="text_extraction"), PlanStep(step_type="ocr"), entities])
    assert rows[-1]["depends_on"] == ["text_extraction"]


def test_plan_step_validates_parameters():
    assert (
        PlanStep(step_type="entity_extraction", parameters={"extractor": "gliner"}).parameters["extractor"] == "gliner"
    )
    with pytest.raises(ValueError):
        PlanStep(step_type="entity_extraction", parameters={"nope": 1})
    with pytest.raises(ValueError):
        PlanStep(step_type="not_a_step")


def test_ocr_runs_on_cpu_and_ignores_retired_options():
    """Runs stored when there was a choice of engine still show and re-run."""
    stored = {"engine": "jina", "figures": True, "force": True}
    assert step_requirements("ocr", stored).pool is StepPool.CPU
    assert step_command("ocr", stored, dataset_id="d1") == ["ocr", "--dataset-id", "d1", "--force"]


def test_readable_files_are_what_each_reader_supports():
    from filetyper.models.magic import DEFAULT_REGISTRY_PATH
    from pyocr.capabilities import SUPPORTED_FILETYPES as SCANS
    from pyparse.parsers.document.images import SUPPORTED_FILETYPES as HOLD_IMAGES

    from cipher.orchestration.extract_tables import TABULAR_FILETYPES

    group_of = {entry["name"]: entry["group"] for entry in json.loads(DEFAULT_REGISTRY_PATH.read_text())}
    for step in (EnrichmentType.OCR, EnrichmentType.IDENTITY_DOCUMENT):
        assert set(READABLE_FILES[step].filetypes) == SCANS
    assert set(READABLE_FILES[EnrichmentType.IMAGE_EXTRACTION].filetypes) == HOLD_IMAGES
    tables = READABLE_FILES[EnrichmentType.TABLE_EXTRACTION]
    assert all(tables.reads(filetype, group=group_of[filetype]) for filetype in TABULAR_FILETYPES)
    for selection in READABLE_FILES.values():
        assert selection.check(group_of) == []


GROUP_OF = {"pdf": "document", "docx": "document", "eml": "email", "jpeg": "image", "gif": "image", "png": "image"}
TEXT, EMBEDDING, SELECTORS = (
    EnrichmentType.TEXT_EXTRACTION,
    EnrichmentType.TEXT_EMBEDDING,
    EnrichmentType.SELECTOR_EXTRACTION,
)


def _reads(params_by_type: dict[EnrichmentType, dict], step: EnrichmentType, **options) -> FiletypeSelection | None:
    return step_files(params_by_type, group_of=GROUP_OF, **options)[step].selection


def test_files_left_out_of_a_step_are_left_out_of_the_steps_that_build_on_it():
    mail_only = {TEXT: {"filetypeGroups": ["email"]}, EMBEDDING: {}, SELECTORS: {}, EnrichmentType.OCR: {}}
    found = step_files(mail_only, group_of=GROUP_OF)
    assert found[TEXT].left_out_by == []
    for step in (EMBEDDING, SELECTORS):
        selection = found[step].selection
        assert selection and selection.filetype_groups == ["email", "image"]
        assert found[step].left_out_by == [TEXT]
    scans = found[EnrichmentType.OCR].selection
    assert scans and "pdf" not in scans.filetypes and "jpeg" in scans.filetypes


def test_earlier_runs_count_with_what_is_planned_now():
    before = {TEXT: FiletypeSelection(filetype_groups=["email"])}
    later = _reads({SELECTORS: {}}, SELECTORS, read_before=before)
    assert later and later.filetype_groups == ["email", "image"]
    again = _reads({TEXT: {"filetypeGroups": ["document"]}, SELECTORS: {}}, SELECTORS, read_before=before)
    assert again and again.filetype_groups == ["document", "email", "image"]


def test_a_plan_filter_narrows_every_step_except_unpacking():
    photos = FiletypeSelection(filetype_groups=["image"], exclude_filetypes=["gif"])
    planned = {step: {} for step in (EnrichmentType.ARCHIVE_EXTRACTION, TEXT, EnrichmentType.FACE_DETECTION)}
    found = step_files(planned, group_of=GROUP_OF, plan_selection=photos)
    assert found[EnrichmentType.ARCHIVE_EXTRACTION].selection == READABLE_FILES[EnrichmentType.ARCHIVE_EXTRACTION]
    assert found[TEXT].selection is None
    assert found[EnrichmentType.FACE_DETECTION].selection == photos


def test_what_a_step_reads_is_kept_in_its_options():
    photos = FiletypeSelection(filetype_groups=["image"], exclude_filetypes=["gif"])
    assert with_files("face_detection", {}, photos) == {"filetypes": [], "excludeFiletypes": ["gif"]}
    assert with_files("ocr", {}, READABLE_FILES[EnrichmentType.OCR]) == {"filetypes": [], "excludeFiletypes": []}
    assert with_files("ocr", {}, FiletypeSelection(filetypes=["pdf"])) == {"filetypes": ["pdf"], "excludeFiletypes": []}
    assert with_files("relationship_extraction", {}, photos) == {}
    only_scans = PlanStep(step_type="entity_extraction", parameters={"filetypeGroups": [], "filetypes": ["pdf"]})
    assert step_command("entity_extraction", only_scans.parameters, dataset_id="d1")[3:] == [
        *("--exclude-filetype-group", "document"),
        *("--exclude-filetype-group", "email"),
        *("--exclude-filetype-group", "image"),
        *("--filetype", "pdf"),
    ]


def test_a_steps_progress_reaches_the_app_in_camel_case():
    step = PlanRun(
        id="r",
        step_type=STAGING_RUN,
        command="load-files",
        status=RunStatus.RUNNING,
        position=0,
        pool=StepPool.CPU,
        progress={"already_staged": 3, "unreadable_paths": ["a_b.txt"]},
    )
    assert step.model_dump(by_alias=True)["progress"] == {"alreadyStaged": 3, "unreadablePaths": ["a_b.txt"]}
    assert step.model_dump()["progress"] == {"already_staged": 3, "unreadable_paths": ["a_b.txt"]}


def _outlook(statuses: dict[str, str]):
    planned = set(statuses)
    return plan_outlook(
        SimpleNamespace(enrichment_type=step, status=status, depends_on=step_dependencies(step, planned))
        for step, status in statuses.items()
    )


def test_a_failure_only_stops_what_needs_it():
    outlook = _outlook(
        {
            "text_extraction": "completed",
            "image_embedding": "failed",
            "plate_detection": "failed",
            "identity_document": "queued",
            "ocr": "queued",
            "text_embedding": "queued",
            "entity_resolution": "queued",
        }
    )
    assert outlook.blocked == {"identity_document"}  # reads the images embedding picks out
    assert outlook.ready == {"ocr"}


def test_finding_people_follows_every_analytic_however_it_ended():
    ended = {"text_extraction": "completed", "entity_extraction": "completed", "plate_detection": "failed"}
    assert _outlook({**ended, "entity_resolution": "queued"}).ready == {"entity_resolution"}
    assert not _outlook({**ended, "ocr": "running", "entity_resolution": "queued"}).ready


def test_a_step_waits_for_a_retry_of_what_it_needs():
    outlook = _outlook({"text_extraction": "queued", "text_embedding": "queued", "language_detection": "queued"})
    assert outlook.ready == {"text_extraction"}
    assert not outlook.blocked


def test_the_remaining_files_wait_for_everything_else():
    """Reading them slows every other step that reads the drive."""
    planned = {"image_embedding", "entity_resolution", "dataset_profile", "remaining_files"}
    assert step_dependencies("remaining_files", planned) == sorted(planned - {"remaining_files"})
    assert "remaining_files" not in step_dependencies("dataset_profile", planned)
    assert step_command("remaining_files", {}, dataset_id="d1") == ["load-remaining-files", "--dataset-id", "d1"]
    assert step_command("staging", {"uri": "/x", "leave_large": True}, dataset_id="d1")[-1] == "--leave-large"


def test_staging_progress_is_camel_case_all_the_way_down():
    large = {"count": 1, "bytes": 9, "by_filetype": [{"filetype": "mp4", "count": 1, "filetype_group": "video"}]}
    run = PlanRun(
        id="r",
        step_type="staging",
        command="",
        status=RunStatus.COMPLETED,
        position=0,
        pool=StepPool.CPU,
        progress={"total_bytes": 5, "large": {**large, "is_left": True}},
    )
    progress = run.model_dump(mode="json", by_alias=True)["progress"]
    assert (progress["totalBytes"], progress["large"]["isLeft"]) == (5, True)
    assert progress["large"]["byFiletype"][0]["filetypeGroup"] == "video"
