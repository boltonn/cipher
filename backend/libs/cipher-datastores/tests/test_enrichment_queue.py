"""Queueing a step for a dataset with more files than one query can take parameters (32,767)."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories import file as file_repository
from cipher.datastores.postgres.repositories.enrichment import PostgresEnrichmentRepository, filetype_scope
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.datastores.postgres.repositories.file import PostgresFileRepository
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection, ProcessingStatus

FILES = 33_000


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


@pytest_asyncio.fixture
async def dataset_id(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"queue-test-{dataset_id}"},
    )
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded, is_encrypted)
               SELECT gen_random_uuid()::text, :id, 'mail.eml', 'email', 'eml', md5(n::text), 'message/rfc822',
                      '/' || n, 'queue-test-' || n, 1, 'file:///mail.eml', now(), n = 1
               FROM generate_series(1, :files) n"""
        ),
        {"id": dataset_id, "files": FILES},
    )
    return dataset_id


@pytest.mark.parametrize("method", ["queue_enrichments_by_filter", "queue_text_readers"])
async def test_queues_every_file_once(session, dataset_id: str, method: str):
    queue = getattr(PostgresEnrichmentRepository(session=session), method)
    step = {"dataset_id": dataset_id, "enrichment_type": EnrichmentType.SELECTOR_EXTRACTION, "filetype_group": "email"}

    assert await queue(**step) == FILES
    assert await queue(**step) == 0

    statuses = await session.execute(
        text(
            """SELECT e.status, count(*) FROM enrichment e JOIN file f ON f.id = e.enrichable_id
               WHERE f.dataset_id = :id AND e.dataset_id = f.dataset_id GROUP BY 1"""
        ),
        {"id": dataset_id},
    )
    assert dict(statuses.tuples().all()) == {"PENDING": FILES - 1, "SKIPPED": 1}


async def test_a_step_reads_and_counts_only_the_files_it_is_set_to(session, dataset_id: str):
    step, queue = EnrichmentType.OCR, PostgresEnrichmentRepository(session=session)
    await session.execute(
        text("UPDATE file SET filetype_group = 'image', filetype = 'jpeg' WHERE dataset_id = :id AND path <= '/2'"),
        {"id": dataset_id},
    )
    photos = FiletypeSelection(filetypes=["jpeg"])
    unscoped = await queue.get_unqueued_files(dataset_id=dataset_id, enrichment_type=step, filetypes=["jpeg", "eml"])
    token = filetype_scope.set((step, photos))
    try:
        scoped = await queue.get_unqueued_files(dataset_id=dataset_id, enrichment_type=step, filetypes=["jpeg", "eml"])
    finally:
        filetype_scope.reset(token)
    assert len(unscoped) == FILES and 0 < len(scoped) < FILES

    mail = {"dataset_id": dataset_id, "enrichment_type": step, "filetype_group": "email"}
    await queue.queue_enrichments_by_filter(**mail)
    everything = await queue.get_enrichment_stats(dataset_id=dataset_id)
    assert everything[step][ProcessingStatus.PENDING] == FILES - len(scoped)
    assert await queue.get_enrichment_stats(dataset_id=dataset_id, files={step: photos}) == {}

    mail_only, both = FiletypeSelection(filetypes=["eml"]), FiletypeSelection(filetypes=["eml", "jpeg"])
    await queue.queue_enrichments_for_files([row["id"] for row in scoped], step)
    counted = [
        sum((await queue.get_enrichment_stats(dataset_id=dataset_id, files={step: read}))[step].values())
        for read in (photos, mail_only, both)
    ]
    assert counted == [len(scoped), FILES - len(scoped), FILES]


async def test_text_sizes_are_scaled_up_from_a_sample(session, dataset_id: str, monkeypatch):
    monkeypatch.setattr(file_repository, "TEXT_SIZE_SAMPLE", 3_000)
    await session.execute(
        text(
            """INSERT INTO extracted_text (id, content, content_format, extractor, date_created, date_last_updated, dataset_ids)
               SELECT encode(sha256((:id || path)::bytea), 'hex'), repeat('a', 50 + 100 * (hashtext(path) & 1)), 'text', 'test',
                      now(), now(), ARRAY[:id] FROM file WHERE dataset_id = :id AND path < '/5'"""
        ),
        {"id": dataset_id},
    )
    await session.execute(
        text(
            "UPDATE file SET text_id = encode(sha256((:id || path)::bytea), 'hex') WHERE dataset_id = :id AND path < '/5'"
        ),
        {"id": dataset_id},
    )
    files, size = (
        await session.execute(
            text(
                """SELECT count(*), sum(octet_length(content)) FROM file JOIN extracted_text t ON t.id = text_id
                   WHERE dataset_id = :id"""
            ),
            {"id": dataset_id},
        )
    ).one()
    sizes = (await PostgresFileRepository(session=session).get_text_sizes(dataset_id))["eml"]
    assert sizes.files == files
    assert sizes.bytes == pytest.approx(size, rel=0.1) and sizes.bytes != size


async def test_the_files_an_analytic_read_are_those_of_all_its_runs(session, dataset_id: str):
    runs, group_of = PostgresEnrichmentRunRepository(session=session), {"eml": "email", "pdf": "document"}

    async def read(**options):
        return await runs.filetypes_read(dataset_id=dataset_id, group_of=group_of, **options)

    async def start(step: EnrichmentType, **params) -> None:
        await runs.start_run(
            enrichment_type=step.value, dataset_id=dataset_id, device="cpu", unit="file", params=params
        )

    assert await read() == {}
    # From a terminal (snake case, with other settings) and from the app.
    await start(
        EnrichmentType.TEXT_EXTRACTION, filetype_groups=["email"], filetypes=[], exclude_filetypes=[], workers=2
    )
    assert (await read())[EnrichmentType.TEXT_EXTRACTION] == FiletypeSelection(filetype_groups=["email"])
    await start(EnrichmentType.TEXT_EXTRACTION, filetypeGroups=["document"], excludeFiletypes=["pdf"])
    await start(EnrichmentType.OCR, filetypes=["pdf"])
    found = await read()
    texts = found[EnrichmentType.TEXT_EXTRACTION]
    assert (sorted(texts.filetype_groups), texts.exclude_filetypes) == (["document", "email"], ["pdf"])
    assert found[EnrichmentType.OCR] == FiletypeSelection(filetypes=["pdf"])
