"""The computer check: the same files every time, and knowing when its plan is over (no DB)."""

from datetime import UTC, datetime

import pytest

from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.orchestration.computer_check import is_plan_over, steps_to_time
from cipher.orchestration.sample_files import _passport_zone, write_sample_files


def test_the_standard_set_is_the_same_every_time(tmp_path):
    count = write_sample_files(tmp_path / "a")
    write_sample_files(tmp_path / "b")
    files = sorted((tmp_path / "a").iterdir())
    assert len(files) == count
    for file in files:
        if file.suffix in {".eml", ".jpg", ".png", ".csv", ".vcf"}:  # PDF and zip hold the time they were written
            assert file.read_bytes() == (tmp_path / "b" / file.name).read_bytes()


def test_the_sample_passports_pass_their_own_checks():
    pyiddoc = pytest.importorskip("pyiddoc")
    zone = _passport_zone(
        surname="DELPOL",
        given_name="ROSTNEV",
        number="X59042963",
        born=datetime(1997, 7, 8, tzinfo=UTC),
        sex="F",
        expires=datetime(2033, 6, 17, tzinfo=UTC),
    )
    assert pyiddoc.parse(zone).is_valid


@pytest.mark.parametrize(
    ("statuses", "is_over"),
    [
        (("running", "queued", "queued"), False),
        (("completed", "queued", "queued"), False),
        (("completed", "failed", "queued"), True),
        (("failed", "queued", "queued"), True),
        (("completed", "completed", "completed"), True),
        (("cancelled", "cancelled", "cancelled"), True),
    ],
)
def test_a_plan_is_over_when_nothing_left_can_run(statuses, is_over):
    chain = ("staging", "text_extraction", "text_embedding")
    rows = [
        EnrichmentRunTable(enrichment_type=step, status=status, depends_on=list(chain[:index]))
        for index, (step, status) in enumerate(zip(chain, statuses, strict=True))
    ]
    assert is_plan_over(rows) is is_over


def test_llm_steps_are_timed_only_when_asked():
    assert {"identity_document", "translation"} <= set(steps_to_time(with_llm=True))
    assert not {"identity_document", "translation", "emblem_matching"} & set(steps_to_time(with_llm=False))
