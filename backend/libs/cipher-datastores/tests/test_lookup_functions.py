"""The lookups non-admins' pages use return exactly the rows their datasets hold, whoever owns the function."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
from cipher.datastores.postgres.scope import Scope, restrict_to
from cipher.schemas.graph.entity import EntityCreate, EntityType
from cipher.schemas.graph.ontology import SelectorType


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session
    restrict_to(None)


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"lookup-functions-test-{dataset_id}"},
    )
    return dataset_id


async def _as_member(session, dataset_id: str) -> None:
    """What `scoped` sets up at the start of a restricted request's transaction."""
    restrict_to(Scope(readable=frozenset({dataset_id}), writable=frozenset({dataset_id})))
    await session.execute(text("SET LOCAL ROLE cipher_member"))
    await session.execute(
        text(
            "SELECT set_config('cipher.dataset_ids', :ids, true), set_config('cipher.member_dataset_ids', :ids, true)"
        ),
        {"ids": f"{{{dataset_id}}}"},
    )


async def test_a_member_finds_only_their_datasets_entities(session):
    mine, theirs = await _dataset(session), await _dataset(session)
    repository = PostgresEntityRepository(session=session)
    ids = {}
    for dataset_id in (mine, theirs):
        entity = await repository.create_entity(
            EntityCreate(
                dataset_ids=[dataset_id], entity_type=EntityType.ORGANIZATION, display_name="Zyxwexley Freight"
            )
        )
        ids[dataset_id] = entity.id
    await session.flush()

    everyone = {r.id for r in await repository.search_by_name(dataset_id=None, query="zyxwexley", limit=50)}
    assert set(ids.values()) <= everyone  # real names may look alike
    await _as_member(session, mine)
    for query in ("zyxwexley", "zyxwexly freight", "zy"):  # contains, misspelt, too short for the function
        found = {r.id for r in await repository.search_by_name(dataset_id=None, query=query, limit=50)}
        assert ids[mine] in found
        assert ids[theirs] not in found


async def test_a_member_finds_only_their_datasets_copies_of_an_email(session):
    mine, theirs = await _dataset(session), await _dataset(session)
    ids = {}
    for dataset_id in (mine, theirs):
        ids[dataset_id] = str(uuid4())
        await session.execute(
            text("""INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path, sha256,
                                      size, uri, date_loaded, metadata)
                    VALUES (:id, :dataset_id, 'lunch.eml', 'email', 'eml', :id, 'message/rfc822', :id, :id,
                            1, 'file:///lunch.eml', now(), '{"meaningful_hash": "zyx-hash"}')"""),
            {"id": ids[dataset_id], "dataset_id": dataset_id},
        )
    repository = PostgresExtractedTextRepository(session=session)
    assert set(await repository.get_email_copies("zyx-hash", "none", None)) == set(ids.values())
    await _as_member(session, mine)
    assert await repository.get_email_copies("zyx-hash", "none", None) == [ids[mine]]


@pytest.mark.parametrize(
    "call",
    [
        "cipher_find_entities('zyxwexley', '%e%', 0.0)",
        "cipher_find_files('filename_like', '%')",
        "cipher_find_files('subject_like', '%')",
    ],
)
async def test_without_a_scope_nothing_is_found(session, call):
    await session.execute(text("SET LOCAL ROLE cipher_member"))
    assert (await session.scalars(text(f"SELECT * FROM {call} LIMIT 1"))).all() == []


async def test_a_member_counts_only_their_datasets_selectors(session):
    mine, theirs = await _dataset(session), await _dataset(session)
    repository = PostgresEntityRepository(session=session)
    for dataset_id, addresses in ((mine, ["zyx1@example.com"]), (theirs, ["zyx2@example.com", "zyx3@example.com"])):
        for address in addresses:
            await repository.get_or_create_selector(
                dataset_ids=[dataset_id],
                selector_type=SelectorType.EMAIL,
                raw_value=address,
                normalized_value=address,
            )
    await session.flush()

    async def emails(dataset_ids: list[str] | None) -> int:
        breakdown = await repository.entity_breakdown(dataset_ids=dataset_ids)
        return sum(item.count for item in breakdown.by_selector_type if item.key == SelectorType.EMAIL)

    assert await emails([mine, theirs]) == 3
    await _as_member(session, mine)
    assert await emails([mine, theirs]) == 1
    assert await emails([theirs]) == 0
    assert await emails(None) == 1
