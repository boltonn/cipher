"""Identity documents in a dataset's images and PDFs (`cipher read-identity-documents`, pyiddoc + Gemma).

Candidates are files whose OCR'd text holds an MRZ or reads like a document (a title, or captions for
several fields), plus images whose CLIP embedding scores as a document (kept as the file's
`identity_document` tag score, the seed of a trained tag head). Each candidate page is OCR'd again with
Indra (its lines are what the MRZ and caption readers need), the MRZ parsed, and the image, OCR text
and the MRZ values whose checks pass are sent to the model, which reads the printed fields and decides
whether it is an identity document at all. MRZ values with passing checks override the model's.

A document (not a specimen) names a provisional person: every name form is an alias, the number is a
`passport` / `national_id` selector the person `has_selector`, and the face printed on it is linked.
A document whose number is already a selector reuses that selector's person. Mentions on the image
(or the PDF's text) are the evidence. See docs/proposals/identity-documents.md.
"""

import asyncio
import base64
import io
import itertools
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from html import unescape
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger
from pyiddoc import (
    MONTH_FIRST_COUNTRIES,
    MrzResult,
    PrintedFields,
    country_code,
    find,
    looks_like_document,
    parse_date,
    printed_order,
    read_printed,
)
from pyocr.capabilities import IMAGE_FILETYPES, PDF_FILETYPES
from pyocr.pages import render_pages
from pyocr.schemas import OcrRequest
from sqlalchemy import bindparam, select, text
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresFileRepository,
    PostgresImageRepository,
)
from cipher.datastores.postgres.repositories.face import PostgresFaceRepository
from cipher.datastores.postgres.repositories.identity_document import PostgresIdentityDocumentRepository
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.orchestration.content_keys import images_done
from cipher.orchestration.identity_document_checks import CHECKED_BY, mrz_values
from cipher.orchestration.identity_document_records import EXTRACTOR, DocumentRecorder
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.layout import TextLine
from cipher.schemas.identity.face import face_annotation_to_face_create
from cipher.schemas.identity.identity_document import (
    DocumentField,
    DocumentFieldName,
    DocumentSex,
    FieldSource,
    IdentityDocumentCreate,
    IdentityDocumentType,
    MrzCheck,
    MrzFormat,
    MrzRepair,
)
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.schemas.interaction.tag import IDENTITY_DOCUMENT_TAG
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from face.api.deps import AsyncInsightFaceModel
    from PIL.Image import Image
    from pyocr.indra import IndraOcr
    from pyprompt import PromptRunner
    from pyprompt.schemas import LlmIdentityDocument
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.orchestration.ocr import ClipTagFilter

TAG = IDENTITY_DOCUMENT_TAG
MAX_IMAGE_SIDE = 2048
# Same model as detect-faces, so the faces match against everyone else's.
PORTRAIT_DETECTOR = "insightface-buffalo_l"
CLIP_TAGS = (
    "a photo of a passport data page",
    "a photo of an open passport with a portrait photo",
    "a scan of a passport",
    "a photo of a national identity card",
    "a photo of a driver's license",
    "a photo of a visa sticker in a passport",
    "a photo of a residence permit card",
)
CLIP_NEGATIVE_TAGS = (
    "a photo of a person",
    "a photo of a group of people",
    "a scan of a document page with text",
    "a screenshot",
    "a photo of a credit card",
    "a photo of a boarding pass",
    "a photo of a business card",
    "a photo of a receipt",
    "a photo of a landscape",
    "a photo of a building",
    "a logo",
    "a photo of a car",
)

_MRZ_ONLY_WHEN_VALID = ("issuing_country", "nationality", "sex")
_LLM_FIELDS = (
    "issuing_country",
    "issuing_authority",
    "document_number",
    "personal_number",
    "surname",
    "given_names",
    "surname_native",
    "given_names_native",
    "nationality",
    "date_of_birth",
    "sex",
    "place_of_birth",
    "date_of_issue",
    "date_of_expiry",
)
_PRINTED_SEX = {"F": "female", "M": "male", "X": "unspecified"}
_SCRIPTS = {
    "CYRILLIC": "Cyrl",
    "ARABIC": "Arab",
    "CJK": "Hani",
    "HANGUL": "Hang",
    "HIRAGANA": "Jpan",
    "KATAKANA": "Jpan",
    "GREEK": "Grek",
    "HEBREW": "Hebr",
    "THAI": "Thai",
    "DEVANAGARI": "Deva",
    "GEORGIAN": "Geor",
    "ARMENIAN": "Armn",
}


@dataclass
class PageReading:
    """One page as read: OCR, MRZ, printed captions and the model's answer."""

    page_number: int
    ocr_text: str
    zone: MrzResult | None
    printed: PrintedFields
    reading: "LlmIdentityDocument | None" = None
    error: str | None = None
    lines: list[TextLine] = field(default_factory=list)


@dataclass
class FileReading:
    """A candidate file's pages worth keeping and the documents read from them."""

    pages: list[PageReading] = field(default_factory=list)
    documents: list[IdentityDocumentCreate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class Counts:
    candidates: int = 0
    read: int = 0
    documents: int = 0
    not_documents: int = 0
    specimens: int = 0
    selectors: int = 0
    failed: int = 0


async def find_candidates(
    session: "AsyncSession", *, dataset_id: str, clip_filter: "ClipTagFilter | None"
) -> dict[str, list[str]]:
    """`file_id -> why it is a candidate` (`mrz`, `words`, `tag`, `clip`) for a dataset's images and PDFs.

    `tag`: an analyst labelled the content `identity_document`.
    """
    reasons: dict[str, list[str]] = {}
    rows = await session.execute(
        text(
            """SELECT f.id, f.filetype, t.content FROM file f JOIN extracted_text t ON t.id = f.text_id
               WHERE f.dataset_id = :dataset_id AND f.filetype = ANY(:filetypes)"""
        ),
        {"dataset_id": dataset_id, "filetypes": sorted(IMAGE_FILETYPES | PDF_FILETYPES)},
    )
    for file_id, _, content in rows:
        content = unescape(content or "")
        if find(content):
            reasons.setdefault(file_id, []).append("mrz")
        elif looks_like_document(content):
            reasons.setdefault(file_id, []).append("words")

    labelled = await session.execute(
        text(
            """SELECT f.id FROM file f WHERE f.dataset_id = :dataset_id AND f.filetype = ANY(:filetypes)
               AND f.sha256 IN (SELECT target_id FROM tag WHERE target_type = 'CONTENT' AND tag = :tag
                                AND source_type = 'USER' AND label = 'POSITIVE')"""
        ),
        {"dataset_id": dataset_id, "filetypes": sorted(IMAGE_FILETYPES | PDF_FILETYPES), "tag": TAG},
    )
    for file_id in labelled.scalars():
        reasons.setdefault(file_id, []).append("tag")

    if clip_filter is not None:
        images = (
            await session.execute(
                text("SELECT id, sha256 FROM file WHERE dataset_id = :dataset_id AND filetype = ANY(:filetypes)"),
                {"dataset_id": dataset_id, "filetypes": sorted(IMAGE_FILETYPES)},
            )
        ).all()
        embeddings = await PostgresImageRepository(session=session).get_embeddings(list({sha for _, sha in images}))
        if missing := sum(sha not in embeddings for _, sha in images):
            logger.warning(f"{missing} images have no CLIP embedding -- run `embed-images` first for them")
        scores = {file_id: clip_filter.score(embeddings[sha]) for file_id, sha in images if sha in embeddings}
        await PostgresFileRepository(session=session).set_tag_scores(
            tag=TAG, scores=scores, model=clip_filter.model_name
        )
        await session.commit()
        for file_id, score in scores.items():
            if score >= clip_filter.threshold:
                reasons.setdefault(file_id, []).append("clip")
        await session.commit()
    return reasons


_REBUILD_STATEMENTS = (
    # portraits linked from documents (an analyst's assignment is kept)
    """UPDATE face f SET person_id = NULL, assignment_method = NULL, assignment_confidence = NULL,
           is_representative = false, is_primary = false
       FROM identity_document d
       WHERE d.dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND f.id = d.face_id AND f.person_id = d.person_id
         AND f.assignment_method = 'AUTOMATIC'""",
    """CREATE TEMP TABLE iddoc_entities ON COMMIT DROP AS
       SELECT DISTINCT entity_id AS id FROM mention
       WHERE dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND extractor = :extractor AND entity_id IS NOT NULL
       UNION SELECT person_id FROM identity_document
       WHERE dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND person_id IS NOT NULL""",
    # inferred number links touching them (only this dataset's: a shared one just leaves it);
    # resolution re-derives any other evidence supports
    """DELETE FROM entity_relationship r USING iddoc_entities t
       WHERE r.dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND r.relationship_type = 'HAS_SELECTOR'
         AND r.source = 'SELECTOR_INFERENCE' AND t.id IN (r.src_entity_id, r.dst_entity_id)""",
    """UPDATE entity_relationship r SET dataset_ids = array_remove(r.dataset_ids, CAST(:dataset_id AS text))
       FROM iddoc_entities t
       WHERE r.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND r.relationship_type = 'HAS_SELECTOR'
         AND r.source = 'SELECTOR_INFERENCE' AND t.id IN (r.src_entity_id, r.dst_entity_id)""",
    "DELETE FROM mention WHERE dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND extractor = :extractor",
    # people and selectors left with no evidence and no edges (verified or analyst-named ones stay):
    # deleted when only this dataset holds them, else they just leave it
    """CREATE TEMP TABLE iddoc_orphans ON COMMIT DROP AS
       SELECT e.id FROM entity e JOIN iddoc_entities t ON t.id = e.id
       WHERE e.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND NOT e.is_verified AND NOT e.is_display_name_set
         AND NOT EXISTS (SELECT 1 FROM mention m WHERE m.entity_id = e.id)
         AND NOT EXISTS (SELECT 1 FROM entity_relationship r WHERE e.id IN (r.src_entity_id, r.dst_entity_id))
         AND NOT EXISTS (SELECT 1 FROM face f WHERE f.person_id = e.id)""",
    """DELETE FROM entity e USING iddoc_orphans o
       WHERE e.id = o.id AND e.dataset_ids = ARRAY[CAST(:dataset_id AS text)]""",
    """UPDATE entity e SET dataset_ids = array_remove(e.dataset_ids, CAST(:dataset_id AS text))
       FROM iddoc_orphans o WHERE e.id = o.id""",
    # documents only this dataset holds (another dataset's copy keeps a shared one)
    """DELETE FROM identity_document
       WHERE dataset_ids = ARRAY[CAST(:dataset_id AS text)] AND NOT is_corrected AND date_rejected IS NULL""",
)


async def rebuild_identity_documents(session: "AsyncSession", *, dataset_id: str) -> None:
    """Drop this step's output in a dataset so it can be read again; analysts' corrections and decisions stay."""
    for statement in _REBUILD_STATEMENTS:
        await session.execute(text(statement), {"dataset_id": dataset_id, "extractor": EXTRACTOR})
    await session.commit()
    logger.info("Dropped earlier identity document output (corrected and rejected documents kept)")


async def queue_identity_documents(
    session: "AsyncSession", *, dataset_id: str, clip_filter: "ClipTagFilter | None", rescan: bool = False
) -> int:
    """Queue candidates not yet read (all of them with `rescan`); returns how many were found."""
    reasons = await find_candidates(session, dataset_id=dataset_id, clip_filter=clip_filter)
    by_reason: dict[str, int] = {}
    for found in reasons.values():
        for reason in found:
            by_reason[reason] = by_reason.get(reason, 0) + 1
    logger.info(f"Identity document candidates: {len(reasons)} files {by_reason}")
    enrichments = PostgresEnrichmentRepository(session=session)
    if rescan:
        await enrichments.requeue(list(reasons), EnrichmentType.IDENTITY_DOCUMENT, create_missing=True)
    else:
        queued = set(
            (
                await session.execute(
                    text(
                        """SELECT enrichable_id FROM enrichment WHERE enrichment_type = :type
                           AND enrichable_type = 'FILE' AND enrichable_id = ANY(:ids)"""
                    ),
                    {"type": EnrichmentType.IDENTITY_DOCUMENT.name, "ids": list(reasons)},
                )
            ).scalars()
        )
        await enrichments.queue_enrichments_for_files(
            [file_id for file_id in reasons if file_id not in queued], EnrichmentType.IDENTITY_DOCUMENT
        )
    await session.commit()
    return len(reasons)


def _data_url(image: "Image") -> str:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def _script(value: str | None) -> str | None:
    """ISO 15924 code of the first letter outside Latin, if any."""
    for char in value or "":
        if char.isalpha():
            script = _SCRIPTS.get(unicodedata.name(char, "").split(" ")[0])
            if script:
                return script
    return None


def _full_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value and len(value) == 10 else None
    except ValueError:
        return None


def _same(a: str | None, b: str | None) -> bool:
    fold = lambda value: "".join(ch for ch in (value or "").casefold() if ch.isalnum())  # noqa: E731
    return fold(a) == fold(b)


def _printed_values(printed: PrintedFields, *, month_first: bool) -> dict[str, str]:
    values = {name: value for name, value in printed.values.items() if not name.startswith("date_")}
    if "sex" in values:
        values["sex"] = _PRINTED_SEX.get(values["sex"].upper()[:1], "unspecified")
    dates = {name: parse_date(value, month_first=month_first) for name, value in printed.values.items()}
    return values | {name: iso for name, iso in dates.items() if name.startswith("date_") and iso}


def _is_month_first(page: PageReading, *, zone_country: str | None) -> bool:
    country = (
        zone_country
        or (page.reading.issuing_country if page.reading else None)
        or page.printed.values.get("issuing_country")
    )
    return (country_code(country) or country) in MONTH_FIRST_COUNTRIES


def _is_repaired(zone: MrzResult, check_name: str | None) -> bool:
    """Whether a repair changed a character the check covers (its digits or its check digit)."""
    for check in zone.checks:
        if check.check != check_name or check.start is None or check.end is None:
            continue
        for repair in zone.repairs:
            if repair.line == check.line and (
                check.start <= repair.position < check.end or repair.position == check.digit_position
            ):
                return True
    return False


def merge_fields(page: PageReading) -> tuple[dict[str, str], dict[DocumentFieldName, DocumentField]]:
    """Each field's value and provenance: checked MRZ, then the model, then failed MRZ, then printed captions."""
    zone = page.zone
    mrz = mrz_values(zone) if zone else {}
    checks = {check.check: check.is_valid for check in zone.checks} if zone else {}
    model = (
        {name: getattr(page.reading, name) for name in _LLM_FIELDS if getattr(page.reading, name, None)}
        if page.reading
        else {}
    )
    month_first = _is_month_first(page, zone_country=mrz.get("issuing_country"))
    for name in ("date_of_birth", "date_of_issue", "date_of_expiry"):
        if model.get(name):
            model[name] = printed_order(model[name], text=page.ocr_text, month_first=month_first)
    printed = _printed_values(page.printed, month_first=month_first)
    values: dict[str, str] = {}
    fields: dict[DocumentFieldName, DocumentField] = {}
    for name in _LLM_FIELDS:
        covering = [check for check in (CHECKED_BY.get(name), "composite") if check and check in checks]
        if name not in CHECKED_BY:
            covering = []
        is_valid = all(checks[check] for check in covering) if covering else None
        mrz_value, model_value = mrz.get(name), model.get(name)
        trusted = mrz_value and (is_valid or (name in _MRZ_ONLY_WHEN_VALID and zone and zone.is_valid))
        # A repair can land on another number that passes its checks too: the model's reading decides then.
        repaired = zone is not None and _is_repaired(zone, CHECKED_BY.get(name))
        if trusted and model_value and not _same(model_value, mrz_value) and repaired:
            trusted, is_valid = False, None
        if trusted:
            value, source = mrz_value, FieldSource.MRZ
            other = model_value if model_value and not _same(model_value, mrz_value) else None
        elif model_value:
            value, source = model_value, FieldSource.LLM
            other = mrz_value if mrz_value and not _same(model_value, mrz_value) else None
        elif mrz_value:
            value, source, other = mrz_value, FieldSource.MRZ, None
        elif printed.get(name):
            value, source, other, covering, is_valid = printed[name], FieldSource.OCR, None, [], None
        else:
            continue
        if not value:
            continue
        if source != FieldSource.MRZ:
            covering, is_valid = ([], None) if other is None else (covering, is_valid if is_valid is False else None)
        values[name] = value
        fields[DocumentFieldName(name)] = DocumentField(
            value=value, source=source, checks=covering, is_valid=is_valid, other_value=other
        )
    return values, fields


def build_document(page: PageReading, *, dataset_id: str, sha256: str, model: str | None) -> IdentityDocumentCreate:
    """The stored row for one page: merged fields plus the MRZ as read, its checks and repairs."""
    values, fields = merge_fields(page)
    fields = box_fields(fields, lines=page.lines)
    zone, reading = page.zone, page.reading
    document_type = IdentityDocumentType.OTHER
    if reading and reading.document_type != "other":
        document_type = IdentityDocumentType(reading.document_type)
    elif zone and zone.document_type:
        document_type = IdentityDocumentType(zone.document_type.value)
    details = dict(zone.details) if zone else {}
    if zone and zone.country_rule:
        details["country_rule"] = zone.country_rule
    if reading and reading.address:
        details["address"] = reading.address
    for name in ("date_of_birth", "date_of_issue", "date_of_expiry"):
        if values.get(name) and not _full_date(values[name]):
            details[f"{name}_partial"] = values[name]
    sex = values.get("sex")
    return IdentityDocumentCreate(
        dataset_ids=[dataset_id],
        sha256=sha256,
        page_number=page.page_number,
        document_type=document_type,
        issuing_country=country_code(values.get("issuing_country")) or values.get("issuing_country"),
        issuing_authority=values.get("issuing_authority"),
        document_number=values.get("document_number"),
        personal_number=values.get("personal_number"),
        surname=values.get("surname"),
        given_names=values.get("given_names"),
        surname_native=values.get("surname_native"),
        given_names_native=values.get("given_names_native"),
        native_script=_script(values.get("surname_native") or values.get("given_names_native")),
        surname_mrz=(zone.surname or None) if zone else None,
        given_names_mrz=(zone.given_names or None) if zone else None,
        nationality=country_code(values.get("nationality")) or values.get("nationality"),
        date_of_birth=_full_date(values.get("date_of_birth")),
        sex=DocumentSex(sex) if sex in {s.value for s in DocumentSex} else None,
        place_of_birth=values.get("place_of_birth"),
        date_of_issue=_full_date(values.get("date_of_issue")),
        date_of_expiry=_full_date(values.get("date_of_expiry")),
        is_specimen=bool(reading and reading.is_specimen),
        details=details,
        mrz_format=MrzFormat(zone.format.value) if zone else None,
        mrz="\n".join(zone.lines) if zone else None,
        is_mrz_valid=zone.is_valid if zone else None,
        is_name_truncated=bool(zone and zone.is_name_truncated),
        mrz_checks=[MrzCheck.model_validate(check.model_dump()) for check in zone.checks] if zone else [],
        mrz_repairs=[MrzRepair.model_validate(repair.model_dump()) for repair in zone.repairs] if zone else [],
        fields=fields,
        model=model if reading else None,
    )


_UNBOXED = {
    DocumentFieldName.SURNAME_MRZ,
    DocumentFieldName.GIVEN_NAMES_MRZ,
    DocumentFieldName.DOCUMENT_TYPE,
    DocumentFieldName.NATIVE_SCRIPT,
    DocumentFieldName.IS_SPECIMEN,
    DocumentFieldName.DETAILS,
}
_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def _key(text: str) -> str:
    """Letters and digits only, upper case: how a value and a printed line are compared."""
    return "".join(char for char in text.upper() if char.isalnum())


def _printed_forms(value: str) -> list[list[str]]:
    """The ways a value may be printed, each as the pieces one line must hold; a full ISO date has several."""
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return [[_key(value)]] if len(_key(value)) >= 4 else []
    year, month, day = value.split("-")
    short, month_name = year[2:], _MONTHS[int(month) - 1] if month.isdigit() and 1 <= int(month) <= 12 else None
    forms = [
        [day + month + year],
        [month + day + year],
        [year + month + day],
        [day + month + short],
        [month + day + short],
    ]
    if month_name:
        forms += [[d + month_name, y] for d in dict.fromkeys([day, str(int(day))]) for y in (year, short)]
    return forms


def _same_row(first: BoundingBox, second: BoundingBox) -> bool:
    """The two boxes overlap by over half the shorter one's height."""
    overlap = min(first.ymax, second.ymax) - max(first.ymin, second.ymin)
    return overlap > 0.5 * min(first.ymax - first.ymin, second.ymax - second.ymin)


def box_fields(
    fields: dict[DocumentFieldName, DocumentField], *, lines: list[TextLine]
) -> dict[DocumentFieldName, DocumentField]:
    """Each read value boxed on the printed line that holds it (the tightest one; MRZ lines skipped).

    OCR splits a widely spaced value ("07 MAR   1981") into pieces, so two neighbours on one row count as a line
    too. Values too short to place for certain (sex, three-letter codes) and the MRZ's own fields stay unboxed.
    """
    single = [line for line in lines if "<" not in line.text]
    pairs = [
        TextLine(
            text=f"{first.text} {second.text}",
            box=BoundingBox(
                xmin=min(first.box.xmin, second.box.xmin),
                ymin=min(first.box.ymin, second.box.ymin),
                xmax=max(first.box.xmax, second.box.xmax),
                ymax=max(first.box.ymax, second.box.ymax),
            ),
        )
        for first, second in itertools.pairwise(single)
        if _same_row(first.box, second.box)
    ]
    printed = [(line, _key(line.text)) for line in [*single, *pairs]]
    boxed = dict(fields)
    for name, document_field in fields.items():
        if name in _UNBOXED or not document_field.value:
            continue
        holding = [
            (len(key), line)
            for line, key in printed
            for form in _printed_forms(document_field.value)
            if all(piece in key for piece in form)
        ]
        if holding:
            line = min(holding, key=lambda pair: pair[0])[1]
            boxed[name] = document_field.model_copy(update={"box": line.box})
    return boxed


async def _ocr_page(ocr: "IndraOcr", image: "Image") -> tuple[str, str, list[TextLine]]:
    """(OCR lines joined, page markdown, the lines with their boxes) for one page image."""
    with tempfile.NamedTemporaryFile(suffix=".png") as handle:
        image.save(handle.name)
        response = await ocr.ocr(Path(handle.name), OcrRequest())
    page = response.pages[0] if response.pages else None
    if page is None:
        return "", "", []
    lines = [line for block in page.blocks for line in block.lines]
    return "\n".join(line.text for line in lines), unescape(page.markdown), lines


async def read_file(
    resource: dict,
    *,
    ocr: "IndraOcr",
    runner: "PromptRunner",
    model: str | None,
    max_pages: int,
    llm_slots: asyncio.Semaphore,
    stored_text: str = "",
    is_labelled: bool = False,
) -> FileReading:
    """OCR, MRZ and model reading of a candidate's pages.

    When the fresh OCR misses an MRZ that `stored_text` (the file's OCR'd text) has, that one is used,
    for an image or a one-page PDF only, so it can't be put on the wrong page. `is_labelled` (an analyst
    labelled the content `identity_document`) keeps an image's page even when the model says it isn't one.
    """
    data = await asyncio.to_thread(read_bytes, resource["uri"])
    is_pdf = resource["filetype"] in PDF_FILETYPES
    pages = await asyncio.to_thread(
        lambda: list(
            render_pages(data, pages=list(range(1, max_pages + 1)) if is_pdf else None, max_side=MAX_IMAGE_SIDE)
        )
    )
    result = FileReading()
    for number, image in pages[: 1 if not is_pdf else max_pages]:
        line_text, markdown, ocr_lines = await _ocr_page(ocr, image)
        zones = find(line_text) or find(markdown) or (find(stored_text) if len(pages) == 1 else [])
        zone = zones[0] if zones else None
        if is_pdf and zone is None and not looks_like_document(markdown):
            continue
        lines = line_text.splitlines() if line_text else [c for row in markdown.splitlines() for c in row.split("|")]
        page = PageReading(
            page_number=number, ocr_text=markdown, zone=zone, printed=read_printed(lines), lines=ocr_lines
        )
        async with llm_slots:
            try:
                page.reading = await runner.read_identity_document(
                    _data_url(image),
                    ocr_text=markdown or None,
                    mrz_fields=(zone.checked_fields() or None) if zone else None,
                    model=model,
                )
            except Exception as error:  # noqa: BLE001 -- the MRZ alone still makes a document
                page.error = str(error)
                logger.warning(f"Model reading failed for {resource['id']} page {number}: {error}")
        result.pages.append(page)
        is_document = (
            (page.reading and page.reading.is_identity_document)
            or (zone is not None and zone.is_valid)
            or (is_labelled and not is_pdf)
        )
        if page.error and not is_document:
            result.errors.append(f"page {number}: {page.error}")
        if is_document:
            result.documents.append(
                build_document(page, dataset_id=resource["dataset_id"], sha256=resource["sha256"], model=model)
            )
    return result


async def read_identity_documents(
    session: "AsyncSession",
    *,
    ocr: "IndraOcr",
    runner: "PromptRunner",
    dataset_id: str,
    model: str | None = None,
    max_pages: int = 10,
    concurrency: int = 4,
    batch_size: int = 16,
    limit: int | None = None,
) -> Counts:
    """Read the queued candidates: documents stored, people and selectors linked."""
    enrichments = PostgresEnrichmentRepository(session=session)
    documents = PostgresIdentityDocumentRepository(session)
    counts = Counts()
    recorder = DocumentRecorder(session)
    llm_slots = asyncio.Semaphore(concurrency)
    pending = await enrichments.count_pending(
        enrichment_type=EnrichmentType.IDENTITY_DOCUMENT,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
    )
    total = min(pending, limit) if limit else pending
    counts.candidates = total
    cache: dict[str, asyncio.Task] = {}
    with tqdm(total=total, desc="Identity documents") as progress:
        while counts.read + counts.failed < total:
            batch = await enrichments.get_pending_batch(
                enrichment_type=EnrichmentType.IDENTITY_DOCUMENT,
                enrichable_type=EnrichableType.FILE,
                batch_size=min(batch_size, total - counts.read - counts.failed),
                dataset_id=dataset_id,
            )
            if not batch:
                break
            await enrichments.mark_processing([item.enrichment.id for item in batch])
            await session.commit()
            stored_texts = {
                file_id: content
                for file_id, content in await session.execute(
                    select(FileTable.id, ExtractedTextTable.content)
                    .join(ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id)
                    .where(FileTable.id.in_([item.resource["id"] for item in batch]))
                )
            }
            labelled = set(
                (
                    await session.execute(
                        text(
                            """SELECT target_id FROM tag WHERE target_type = 'CONTENT' AND tag = :tag
                               AND source_type = 'USER' AND label = 'POSITIVE' AND target_id = ANY(:sha256s)"""
                        ),
                        {"tag": TAG, "sha256s": [item.resource["sha256"] for item in batch]},
                    )
                ).scalars()
            )
            # an image another copy already read is not read again: its stored documents stand
            already_read = await images_done(
                session,
                sha256s={item.resource["sha256"] for item in batch},
                enrichment_type=EnrichmentType.IDENTITY_DOCUMENT,
            )
            for item in batch:
                sha = item.resource["sha256"]
                if sha not in cache and sha not in already_read:
                    cache[sha] = asyncio.create_task(
                        read_file(
                            item.resource,
                            ocr=ocr,
                            runner=runner,
                            model=model,
                            max_pages=max_pages,
                            llm_slots=llm_slots,
                            stored_text=unescape(stored_texts.get(item.resource["id"]) or ""),
                            is_labelled=sha in labelled,
                        )
                    )
            completed, failed = [], {}
            for item in batch:
                resource = item.resource
                try:
                    if resource["sha256"] in already_read and resource["sha256"] not in cache:
                        counts.documents += len(await documents.list_for_image(resource["sha256"]))
                        completed.append(item.enrichment.id)
                        counts.read += 1
                        continue
                    reading = await cache[resource["sha256"]]
                    if not reading.documents and reading.errors:
                        raise RuntimeError(f"model reading failed: {'; '.join(reading.errors)}")
                    if not reading.documents:
                        counts.not_documents += 1
                    for created in reading.documents:
                        stored = await documents.save(created)
                        if stored is None:
                            logger.info(f"Document on {resource['id']} was corrected or rejected by an analyst; kept")
                            continue
                        counts.documents += 1
                        counts.selectors += await recorder.record(stored)
                        counts.specimens += stored.is_specimen
                    await session.commit()
                    completed.append(item.enrichment.id)
                    counts.read += 1
                except Exception as error:
                    await session.rollback()
                    logger.exception(f"Identity document reading failed for file {resource['id']}")
                    failed[item.enrichment.id] = error
                    counts.failed += 1
            await enrichments.mark_completed_batch(completed)
            await enrichments.mark_failed(failed)
            await session.commit()
            progress.update(len(batch))
    logger.success(
        f"Identity documents: {counts.read} files read, {counts.documents} documents "
        f"({counts.specimens} specimens), {counts.not_documents} not documents; "
        f"{counts.selectors} new selectors, {counts.failed} failed. Run `resolve-entities` to match and link the people"
    )
    return counts


async def find_missing_portraits(session: "AsyncSession", *, model: "AsyncInsightFaceModel", dataset_id: str) -> int:
    """Look again, turned and closer, for the portrait on document photos where face detection found no face.

    Image documents only (page 1); new faces are stored like `detect-faces` stores them, so `resolve-entities`
    links the portrait. Returns how many documents got a face.
    """
    rows = await session.execute(
        text(
            """SELECT DISTINCT ON (d.sha256) d.sha256, f.uri FROM identity_document d
               JOIN file f ON f.sha256 = d.sha256 AND f.dataset_id = :dataset_id
               JOIN image i ON i.id = d.sha256
               WHERE d.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND d.page_number = 1 AND d.date_rejected IS NULL
                 AND f.filetype IN :images
                 AND NOT EXISTS (SELECT 1 FROM face x WHERE x.image_id = d.sha256 AND x.date_rejected IS NULL)"""
        ).bindparams(bindparam("images", expanding=True)),
        {"dataset_id": dataset_id, "images": list(IMAGE_FILETYPES)},
    )
    faces = PostgresFaceRepository(session=session)
    found = 0
    from cipher.utils.images import open_upright  # noqa: PLC0415

    for sha256, uri in rows.all():
        image = await asyncio.to_thread(lambda uri=uri: open_upright(read_bytes(uri)))
        annotations = await asyncio.to_thread(model.find_portrait, image)
        if not annotations:
            continue
        await faces.add_faces_batch(
            [
                face_annotation_to_face_create(
                    annotation, image_id=sha256, detector_model=PORTRAIT_DETECTOR, embedding_model=PORTRAIT_DETECTOR
                )
                for annotation in annotations
            ]
        )
        await session.commit()
        found += 1
    logger.info(f"Portraits: {found} of the document photos with no face had one when looked at again")
    return found
