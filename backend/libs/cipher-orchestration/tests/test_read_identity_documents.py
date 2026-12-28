"""Merging the MRZ, the model's reading and printed captions into one identity document."""

from datetime import UTC, date, datetime

import pytest

pytest.importorskip("pyiddoc")
pytest.importorskip("pyocr")

from pyiddoc import find, read_printed  # noqa: E402
from pyprompt.schemas import LlmIdentityDocument  # noqa: E402

from cipher.orchestration.identity_document_records import claims, name_forms  # noqa: E402
from cipher.orchestration.read_identity_documents import PageReading, build_document  # noqa: E402
from cipher.schemas.identity.identity_document import (  # noqa: E402
    FieldSource,
    IdentityDocument,
    IdentityDocumentType,
)

TD3 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"


def _reading(**overrides) -> LlmIdentityDocument:
    values = dict(
        is_identity_document=True,
        document_type="passport",
        is_specimen=False,
        issuing_country="UTO",
        issuing_authority=None,
        document_number="L898902C3",
        personal_number=None,
        surname="ERIKSSON",
        given_names="ANNA MARIA",
        surname_native=None,
        given_names_native=None,
        nationality="UTO",
        date_of_birth="1974-08-12",
        sex="female",
        place_of_birth="ZENITH",
        date_of_issue=None,
        date_of_expiry="2012-04-15",
        address=None,
    )
    return LlmIdentityDocument.model_validate(values | overrides)


def _document(reading: LlmIdentityDocument | None, text: str = TD3):
    zones = find(text)
    page = PageReading(page_number=1, ocr_text=text, zone=zones[0] if zones else None, printed=read_printed([]))
    page.reading = reading
    return build_document(page, dataset_id="d", sha256="s", model="gemma")


def test_checked_mrz_wins_and_keeps_the_model_value():
    """A number whose check passes overrides a misread; the model's value is kept beside it."""
    document = _document(_reading(document_number="L898902C8", date_of_birth="1974-08-13"))
    assert document.document_number == "L898902C3"
    assert document.fields["document_number"].source == FieldSource.MRZ
    assert document.fields["document_number"].is_valid is True
    assert document.fields["document_number"].other_value == "L898902C8"
    assert document.date_of_birth == date(1974, 8, 12)
    assert document.is_mrz_valid and document.mrz_checks


def test_model_fills_what_the_mrz_lacks():
    """Place of birth only the printed zone has; names keep the MRZ spelling separately."""
    document = _document(_reading())
    assert document.place_of_birth == "ZENITH"
    assert document.fields["place_of_birth"].source == FieldSource.LLM
    assert (document.surname_mrz, document.given_names_mrz) == ("ERIKSSON", "ANNA MARIA")
    assert document.document_type == IdentityDocumentType.PASSPORT


def test_failed_check_falls_back_to_the_model():
    """A date whose check fails loses to the model, and the failed MRZ value is shown as invalid."""
    broken = TD3.replace("7408122F", "7408132F")
    document = _document(_reading(), text=broken)
    field = document.fields["date_of_birth"]
    assert field.source == FieldSource.LLM and field.value == "1974-08-12"
    assert field.other_value == "1974-08-13" and field.is_valid is False


def test_repair_that_disagrees_with_the_model_does_not_win():
    """`L898902C4` is repaired to `LB98902C4`, which passes its checks; the model read `L898902C3`."""
    broken = TD3.replace("L898902C36", "L898902C46")
    document = _document(_reading(), text=broken)
    field = document.fields["document_number"]
    assert field.source == FieldSource.LLM and field.value == "L898902C3"
    assert field.other_value == "LB98902C4" and field.is_valid is None


def test_no_model_reading_still_stores_the_mrz():
    """Without the model, the MRZ alone gives the fields."""
    document = _document(None)
    assert document.surname == "ERIKSSON" and document.fields["surname"].source == FieldSource.MRZ
    assert document.model is None


def test_name_forms_are_aliases_once():
    """Printed Latin, native script and MRZ forms; the same name after normalization is kept once."""
    stored = IdentityDocument(
        **_document(_reading(surname_native="ЭРИКССОН", given_names_native="АННА")).model_dump(),
        id="x",
        date_created=datetime.now(UTC),
        date_updated=datetime.now(UTC),
    )
    assert name_forms(stored) == ["ANNA MARIA ERIKSSON", "АННА ЭРИКССОН"]
    assert stored.native_script == "Cyrl"


def test_claims_are_attribute_values():
    """A document claims ISO date of birth, ICAO nationality, sex and place of birth for its holder."""
    created = _document(_reading(nationality="United States of America"))
    stored = IdentityDocument(
        **created.model_dump(), id="x", date_created=datetime.now(UTC), date_updated=datetime.now(UTC)
    )
    assert claims(stored) == {
        "date_of_birth": "1974-08-12",
        "nationality": "UTO",
        "sex": "female",
        "place_of_birth": "ZENITH",
    }
    without_mrz = _document(_reading(nationality="United States of America"), text="")
    assert without_mrz.nationality == "USA"


async def test_each_text_is_checked_once():
    """What the check finds is kept on the text, so counting likely documents reads no text."""
    from sqlalchemy import text

    from cipher.datastores.postgres.testing import rolled_back_session
    from cipher.orchestration.identity_document_texts import check_texts

    texts = {"zone": TD3, "words": "UTOPIA\nPASSPORT", "letter": "Thanks for the invoice, see you on Monday."}
    async with rolled_back_session() as session:
        await session.execute(
            text(
                "INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES ('t', 'id-texts', now(), now())"
            )
        )
        for name, content in texts.items():
            values = {"id": f"id-text-{name}", "content": content}
            await session.execute(
                text(
                    """INSERT INTO extracted_text (id, content, content_format, extractor, dataset_ids, date_created,
                                                   date_last_updated)
                       VALUES (:id, :content, 'plain', 'pyocr', ARRAY['t'], now(), now())"""
                ),
                values,
            )
            await session.execute(
                text(
                    """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                         sha256, size, uri, date_loaded, text_id)
                       VALUES (:id, 't', :id, 'image', 'jpeg', :id, 'x', :id, :id, 1, :id, now(), :id)"""
                ),
                {"id": values["id"]},
            )

        async def marks() -> dict[str, bool | None]:
            rows = await session.execute(
                text("SELECT id, is_identity_document_candidate FROM extracted_text WHERE id LIKE 'id-text-%'")
            )
            return {text_id.removeprefix("id-text-"): mark for text_id, mark in rows.tuples()}

        await check_texts(session, dataset_id="t")
        assert await marks() == {"zone": True, "words": True, "letter": False}

        await session.execute(
            text("UPDATE extracted_text SET is_identity_document_candidate = false WHERE id = 'id-text-zone'")
        )
        await check_texts(session, dataset_id="t")
        assert (await marks())["zone"] is False
