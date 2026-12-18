"""An identity document as a structured record: what `resolve-entities` reads to find its holder.

One record per document (`mentioned_type` structured_field, `mentioned_id` the document's id,
`field_path` `identity_document`): the holder's name (unresolved until resolution matches it), their
attribute claims (date of birth, nationality, sex, place of birth) and the document number as a
selector. Resolution creates or matches the person and links the selector (`has_selector`), like a
contact card; `identity_document_links` then gives the person the other name forms and the portrait.
Shared by `cipher read-identity-documents` and the API's corrections, so it imports no OCR or model.
"""

from functools import partial

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import PostgresEntityRepository, PostgresMentionRepository
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.places import country_code
from cipher.schemas.graph.mention import MentionCreate, MentionedType
from cipher.schemas.graph.ontology import EntityType, SelectorType
from cipher.schemas.identity.identity_document import (
    DocumentSex,
    FieldSource,
    IdentityDocument,
    IdentityDocumentType,
)

EXTRACTOR = "iddoc"
FIELD_PATH = "identity_document"
"""`field_path` of a document's record mentions: one record per document (`mentioned_id` = its id)."""

# The number a document type gives a person (a visa's MRZ number is the passport's).
NUMBER_SELECTOR: dict[IdentityDocumentType, SelectorType] = {
    IdentityDocumentType.PASSPORT: SelectorType.PASSPORT,
    IdentityDocumentType.TRAVEL_DOCUMENT: SelectorType.PASSPORT,
    IdentityDocumentType.VISA: SelectorType.PASSPORT,
    IdentityDocumentType.IDENTITY_CARD: SelectorType.NATIONAL_ID,
    IdentityDocumentType.RESIDENCE_PERMIT: SelectorType.NATIONAL_ID,
    IdentityDocumentType.DRIVING_LICENCE: SelectorType.DRIVING_LICENCE,
}
_SURNAME_FIRST = {"Hani", "Hang", "Jpan"}


def name_forms(document: IdentityDocument) -> list[str]:
    """Every spelling of the holder's name, best first: printed Latin, native script, the MRZ's (unless truncated)."""
    forms = []
    if document.surname or document.given_names:
        forms.append(" ".join(p for p in (document.given_names, document.surname) if p))
    if document.surname_native or document.given_names_native:
        parts = (document.given_names_native, document.surname_native)
        if document.native_script in _SURNAME_FIRST:
            forms.append("".join(p for p in reversed(parts) if p))
        else:
            forms.append(" ".join(p for p in parts if p))
    has_printed = bool(forms)
    if (document.surname_mrz or document.given_names_mrz) and not (document.is_name_truncated and has_printed):
        forms.append(" ".join(p for p in (document.given_names_mrz, document.surname_mrz) if p))
    seen, unique = set(), []
    for form in forms:
        key = normalize_name(form)
        if key and key not in seen:
            seen.add(key)
            unique.append(form)
    return unique


def claims(document: IdentityDocument) -> dict[str, str]:
    """What the document asserts about its holder, as attribute values (ISO date, alpha-2 country, sex word).

    A nationality with no ISO country (ICAO `XXA` stateless, `UNO`) keeps its ICAO code.
    """
    values = {
        "date_of_birth": document.date_of_birth.isoformat() if document.date_of_birth else None,
        "nationality": country_code(document.nationality) or document.nationality,
        "sex": document.sex.value if document.sex in (DocumentSex.FEMALE, DocumentSex.MALE) else None,
        "place_of_birth": document.place_of_birth,
    }
    return {name: value for name, value in values.items() if value}


def _claim_confidence(document: IdentityDocument, field_name: str) -> float:
    """1.0 for a value MRZ checks vouch for, 0.9 read by the model, 0.8 from captions alone."""
    field_info = document.fields.get(field_name)
    if field_info is None:
        return 0.9
    if field_info.source == FieldSource.MRZ and field_info.is_valid:
        return 1.0
    return {FieldSource.USER: 1.0, FieldSource.OCR: 0.8}.get(field_info.source, 0.9)


class DocumentRecorder:
    """Writes a document as a structured record for `resolve-entities`: name, number, attribute claims."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.entities = PostgresEntityRepository(session=session)
        self.mentions = PostgresMentionRepository(session=session)

    async def _selector(self, document: IdentityDocument) -> tuple[str, SelectorType, str, bool] | None:
        """(selector entity id, type, normalized number, created), or None when the number does not validate."""
        from pyselectors import normalize_selector

        selector_type = NUMBER_SELECTOR.get(document.document_type)
        if selector_type is None or not document.document_number:
            return None
        value, attributes = normalize_selector(selector_type, document.document_number)
        if value is None:
            logger.info(f"{selector_type.value} number on document {document.id} did not validate; no selector")
            return None
        attributes = {**attributes, "document_type": document.document_type.value}
        if document.issuing_country:
            attributes["issuing_country"] = document.issuing_country
        entity, created = await self.entities.get_or_create_selector(
            dataset_id=document.dataset_ids[0] if document.dataset_ids else None,
            selector_type=selector_type,
            raw_value=document.document_number,
            normalized_value=value,
            display_name=value,
            attributes=attributes,
        )
        return entity.id, selector_type, value, created

    async def record(self, document: IdentityDocument) -> bool:
        """Replace the document's record mentions (specimens, rejected and nameless documents get none).

        A document is read once per image, but its mentions are per copy: one set for every file holding
        the image, in that file's dataset, so evidence and resolution stay per dataset.

        Returns whether a new selector was created.
        """
        await self.mentions.delete_extractor_mentions(mentioned_id=document.id, extractor=EXTRACTOR)
        forms = name_forms(document)
        copies = (
            await self.session.execute(
                select(FileTable.id, FileTable.dataset_id).where(FileTable.sha256 == document.sha256)
            )
        ).all()
        if document.is_specimen or document.date_rejected or not forms or not copies:
            await self.session.commit()
            return False
        common = partial(
            MentionCreate,
            mentioned_type=MentionedType.STRUCTURED_FIELD,
            mentioned_id=document.id,
            field_path=FIELD_PATH,
            context=f"{document.document_type.value.replace('_', ' ')} · page {document.page_number}",
            extractor=EXTRACTOR,
            extraction_model=document.model,
        )
        # One name per record: the other forms become aliases once it resolves (identity_document_links).
        rows = [
            common(
                entity_id=document.person_id,
                surface_text=forms[0],
                entity_type=EntityType.PERSON,
                entity_attribute="name",
                normalized_value=normalize_name(forms[0]),
                extraction_confidence=1.0,
            )
        ]
        for attribute, value in claims(document).items():
            rows.append(
                common(
                    entity_id=document.person_id,
                    surface_text=value,
                    entity_type=EntityType.PERSON,
                    entity_attribute=attribute,
                    normalized_value=value,
                    extraction_confidence=_claim_confidence(document, attribute),
                )
            )
        created = False
        if selector := await self._selector(document):
            selector_id, selector_type, number, created = selector
            rows.append(
                common(
                    entity_id=selector_id,
                    surface_text=document.document_number,
                    entity_type=EntityType.SELECTOR,
                    entity_attribute="value",
                    selector_type=selector_type,
                    normalized_value=number,
                    extraction_confidence=_claim_confidence(document, "document_number"),
                )
            )
        await self.mentions.add_mentions_batch(
            [
                row.model_copy(update={"file_id": file_id, "dataset_ids": [dataset_id]})
                for file_id, dataset_id in copies
                for row in rows
            ]
        )
        await self.session.commit()
        return created
