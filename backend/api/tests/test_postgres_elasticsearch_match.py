"""Postgres and Elasticsearch return identical results for every read repository on the same data.

Runs against the dev Postgres and Elasticsearch from `.env`, and skips when Elasticsearch isn't configured or
reachable. Copies Postgres into Elasticsearch first (slow), then compares every exact-result method on the dataset
with the most mentions.
Name search is compared by overlap only: Elasticsearch ranks across scripts, Postgres by trigram.
See docs/datastores.md.
"""

from contextlib import AsyncExitStack
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from pydantic_core import to_jsonable_python
from sqlalchemy import text

from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.entity import EntitySearchParameters, EntitySortField
from cipher.schemas.graph.entity_match import EntityMatchSearchParameters
from cipher.schemas.graph.entity_relationship import RelationshipSearchParameters
from cipher.schemas.graph.mention import MentionSearchParameters
from cipher.schemas.ingestion.file import FileBrowserRequest, FileInstanceSortField

pytestmark = [
    pytest.mark.asyncio(loop_scope="module"),
]


def _cases(*cases: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """Keyword-argument cases for one search, typed so they splat into any request model."""
    return cases


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def backends():
    from cipher.api.deps.connections import get_session
    from cipher.api.settings import Settings
    from cipher.datastores.elasticsearch.client import get_async_client
    from cipher.datastores.elasticsearch.projections import PROJECTIONS
    from cipher.datastores.elasticsearch.repositories.comment import ElasticsearchCommentRepository
    from cipher.datastores.elasticsearch.repositories.dataset import ElasticsearchDatasetRepository
    from cipher.datastores.elasticsearch.repositories.dataset_profile import ElasticsearchDatasetProfileRepository
    from cipher.datastores.elasticsearch.repositories.entity import ElasticsearchEntityRepository
    from cipher.datastores.elasticsearch.repositories.entity_match import ElasticsearchEntityMatchRepository
    from cipher.datastores.elasticsearch.repositories.event import ElasticsearchEventRepository
    from cipher.datastores.elasticsearch.repositories.extracted_text import ElasticsearchExtractedTextRepository
    from cipher.datastores.elasticsearch.repositories.face import ElasticsearchFaceRepository
    from cipher.datastores.elasticsearch.repositories.face_match import ElasticsearchFaceMatchRepository
    from cipher.datastores.elasticsearch.repositories.file import ElasticsearchFileRepository
    from cipher.datastores.elasticsearch.repositories.global_search import ElasticsearchGlobalSearchRepository
    from cipher.datastores.elasticsearch.repositories.graph import ElasticsearchGraphRepository
    from cipher.datastores.elasticsearch.repositories.image import ElasticsearchImageRepository
    from cipher.datastores.elasticsearch.repositories.location import ElasticsearchLocationRepository
    from cipher.datastores.elasticsearch.repositories.mention import ElasticsearchMentionRepository
    from cipher.datastores.elasticsearch.repositories.mention_relationship import (
        ElasticsearchMentionRelationshipRepository,
    )
    from cipher.datastores.elasticsearch.repositories.name_suggestion import ElasticsearchNameSuggestionRepository
    from cipher.datastores.elasticsearch.repositories.person import ElasticsearchPersonRepository
    from cipher.datastores.elasticsearch.repositories.relationship_candidate import (
        ElasticsearchRelationshipCandidateRepository,
    )
    from cipher.datastores.elasticsearch.repositories.search_record import ElasticsearchSearchRecordRepository
    from cipher.datastores.elasticsearch.repositories.table_mapping import ElasticsearchTableMappingRepository
    from cipher.datastores.elasticsearch.repositories.tag import ElasticsearchTagRepository
    from cipher.datastores.elasticsearch.repositories.user import ElasticsearchUserRepository
    from cipher.datastores.elasticsearch.sync import sync
    from cipher.datastores.postgres.repositories.comment import PostgresCommentRepository
    from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
    from cipher.datastores.postgres.repositories.dataset_profile import PostgresDatasetProfileRepository
    from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
    from cipher.datastores.postgres.repositories.entity_match import PostgresEntityMatchRepository
    from cipher.datastores.postgres.repositories.entity_relationship_candidate import (
        PostgresRelationshipCandidateRepository,
    )
    from cipher.datastores.postgres.repositories.event import PostgresEventRepository
    from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
    from cipher.datastores.postgres.repositories.face import PostgresFaceRepository
    from cipher.datastores.postgres.repositories.face_match import PostgresFaceMatchRepository
    from cipher.datastores.postgres.repositories.file import PostgresFileRepository
    from cipher.datastores.postgres.repositories.global_search import PostgresGlobalSearchRepository
    from cipher.datastores.postgres.repositories.graph import PostgresGraphRepository
    from cipher.datastores.postgres.repositories.image import PostgresImageRepository
    from cipher.datastores.postgres.repositories.location import PostgresLocationRepository
    from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
    from cipher.datastores.postgres.repositories.mention_relationship import PostgresMentionRelationshipRepository
    from cipher.datastores.postgres.repositories.name_suggestion import PostgresNameSuggestionRepository
    from cipher.datastores.postgres.repositories.person import PostgresPersonRepository
    from cipher.datastores.postgres.repositories.search_record import PostgresSearchRecordRepository
    from cipher.datastores.postgres.repositories.table_mapping import PostgresTableMappingRepository
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
    from cipher.datastores.postgres.repositories.user import PostgresUserRepository

    elasticsearch = Settings().elasticsearch
    if elasticsearch is None:
        pytest.skip("no ELASTICSEARCH__* settings")
    async with AsyncExitStack() as stack:
        try:
            client = await stack.enter_async_context(get_async_client(elasticsearch))
        except RuntimeError:  # it checks the connection on the way in
            pytest.skip("Elasticsearch is not reachable")
        session = await stack.enter_async_context(get_session())
        for projection in PROJECTIONS.values():
            await sync(session, client, projection, reconcile=True)
        await client.indices.refresh(index="cipher-*")
        yield {
            "session": session,
            "entity": (PostgresEntityRepository(session=session), ElasticsearchEntityRepository(client=client)),
            "mention": (PostgresMentionRepository(session=session), ElasticsearchMentionRepository(client=client)),
            "entity_match": (
                PostgresEntityMatchRepository(session=session),
                ElasticsearchEntityMatchRepository(client=client),
            ),
            "graph": (PostgresGraphRepository(session=session), ElasticsearchGraphRepository(client=client)),
            "file": (PostgresFileRepository(session=session), ElasticsearchFileRepository(client=client)),
            "image": (PostgresImageRepository(session=session), ElasticsearchImageRepository(client=client)),
            "face": (PostgresFaceRepository(session=session), ElasticsearchFaceRepository(client=client)),
            "face_match": (
                PostgresFaceMatchRepository(session=session),
                ElasticsearchFaceMatchRepository(client=client),
            ),
            "person": (PostgresPersonRepository(session=session), ElasticsearchPersonRepository(client=client)),
            "event": (PostgresEventRepository(session=session), ElasticsearchEventRepository(client=client)),
            "location": (PostgresLocationRepository(session=session), ElasticsearchLocationRepository(client=client)),
            "table_mapping": (
                PostgresTableMappingRepository(session=session),
                ElasticsearchTableMappingRepository(client=client),
            ),
            "tag": (PostgresTagRepository(session=session), ElasticsearchTagRepository(client=client)),
            "comment": (PostgresCommentRepository(session=session), ElasticsearchCommentRepository(client=client)),
            "search_record": (
                PostgresSearchRecordRepository(session=session),
                ElasticsearchSearchRecordRepository(client=client),
            ),
            "client": client,
            "global_search": (
                PostgresGlobalSearchRepository(session=session),
                ElasticsearchGlobalSearchRepository(client=client),
            ),
            "user": (PostgresUserRepository(session=session), ElasticsearchUserRepository(client=client)),
            "dataset": (PostgresDatasetRepository(session=session), ElasticsearchDatasetRepository(client=client)),
            "dataset_profile": (
                PostgresDatasetProfileRepository(session=session),
                ElasticsearchDatasetProfileRepository(client=client),
            ),
            "name_suggestion": (
                PostgresNameSuggestionRepository(session=session),
                ElasticsearchNameSuggestionRepository(client=client),
            ),
            "relationship_candidate": (
                PostgresRelationshipCandidateRepository(session=session),
                ElasticsearchRelationshipCandidateRepository(client=client),
            ),
            "mention_relationship": (
                PostgresMentionRelationshipRepository(session=session),
                ElasticsearchMentionRelationshipRepository(client=client),
            ),
            "extracted_text": (
                PostgresExtractedTextRepository(session=session),
                ElasticsearchExtractedTextRepository(client=client),
            ),
        }


async def _one(session, sql: str):
    return (await session.execute(text(sql))).first()


async def _same(pair, method: str, **kwargs) -> None:
    postgres, elasticsearch = pair
    expected = to_jsonable_python(await getattr(postgres, method)(**kwargs))
    assert to_jsonable_python(await getattr(elasticsearch, method)(**kwargs)) == expected, f"{method}({kwargs})"


def _rounded(value):
    """Similarity scores to 4 places: Elasticsearch scores are float32, pgvector's float8."""
    if isinstance(value, dict):
        return {k: round(v, 4) if k == "similarityScore" else _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return value


async def _close(pair, method: str, **kwargs) -> None:
    postgres, elasticsearch = pair
    expected = _rounded(to_jsonable_python(await getattr(postgres, method)(**kwargs), by_alias=True))
    assert _rounded(to_jsonable_python(await getattr(elasticsearch, method)(**kwargs), by_alias=True)) == expected, (
        f"{method}({kwargs})"
    )


async def _neighbours(pair, method: str, *, recall: float = 0.9, **kwargs) -> None:
    """Approximate nearest neighbours (BBQ / binary-quantized HNSW): mostly the same hits, same scores."""
    postgres, elasticsearch = pair
    expected = {r.id: r.similarity_score for r in (await getattr(postgres, method)(**kwargs)).data}
    found = {r.id: r.similarity_score for r in (await getattr(elasticsearch, method)(**kwargs)).data}
    shared = expected.keys() & found.keys()
    assert len(shared) >= recall * min(len(expected), len(found)), method
    assert all(abs(expected[i] - found[i]) < 1e-3 for i in shared), method


async def test_entities(backends):
    session, pair = backends["session"], backends["entity"]
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM mention GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (top,) = await _one(
        session, "SELECT entity_id FROM mention WHERE entity_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    selector = await _one(session, "SELECT normalized_value, dataset_ids FROM selector LIMIT 1")
    await _same(pair, "get_entity", entity_id=top)
    for sort_by in EntitySortField:
        if sort_by == EntitySortField.RELEVANCE:
            continue
        order = SortOrder.ASC if sort_by == EntitySortField.DISPLAY_NAME else SortOrder.DESC
        for extra in _cases(
            {},
            {"exclude_source_tags": ["promotions", "spam"]},
            {"provisional": True},
            {"entity_type": "organization"},
            {"tags": ["vendor"]},
            {"negative_tags": ["vendor"]},
            {"entity_type": "organization", "is_top_level": True},
            {"entity_type": "organization", "is_top_level": False},
        ):
            request = EntitySearchParameters(
                dataset_ids=[dataset_id], sort_by=sort_by, sort_order=order, limit=20, **extra
            )
            await _same(pair, "list_entities", request=request)
    await _same(pair, "entity_breakdown", dataset_ids=[dataset_id])
    await _same(
        pair, "search_by_selector", dataset_id=selector.dataset_ids[0], normalized_value=selector.normalized_value
    )
    owners = [
        r[0]
        for r in (
            await session.execute(
                text("SELECT src_entity_id FROM entity_relationship WHERE relationship_type = 'HAS_SELECTOR' LIMIT 30")
            )
        ).all()
    ]
    postgres, elasticsearch = pair
    key = lambda o: (o.display_name, o.selector_id)  # noqa: E731
    assert sorted(await postgres.owned_selectors(owners), key=key) == sorted(
        await elasticsearch.owned_selectors(owners), key=key
    )
    named = await _dataset_with_most_mentions(session)
    surname = (await _top_person_name(session, named)).split()[-1]
    found = {r.id for r in await postgres.search_by_name(dataset_id=named, query=surname, limit=10)}
    assert (
        len(found & {r.id for r in await elasticsearch.search_by_name(dataset_id=named, query=surname, limit=20)})
        >= len(found) // 2
    )


async def test_mentions(backends):
    session, pair = backends["session"], backends["mention"]
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM mention GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (top,) = await _one(
        session, "SELECT entity_id FROM mention WHERE entity_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (mention_id,) = await _one(session, "SELECT id FROM mention LIMIT 1")
    await _same(pair, "get_mention", mention_id=mention_id)
    for params in _cases(
        {"entity_id": top},
        {"dataset_ids": [dataset_id], "resolved": False, "entity_attribute": "name"},
        {"dataset_ids": [dataset_id], "provenance": "email_header"},
    ):
        await _same(pair, "list_mentions", request=MentionSearchParameters(limit=30, **params))
    for page in (1, 3):
        await _same(pair, "entity_sources", entity_id=top, dataset_ids=[dataset_id], page=page, limit=20)
    surname = (await _top_person_name(session, dataset_id)).split()[-1]
    for params in _cases(
        {}, {"exclude_source_tags": ["promotions", "spam"]}, {"has_resolution": True}, {"query": surname}
    ):
        await _same(pair, "unresolved_name_group_page", dataset_ids=[dataset_id], limit=25, **params)
    await _same(pair, "names_for_entity", entity_id=top)
    names = [
        r[0]
        for r in (
            await session.execute(
                text(
                    "SELECT normalized_value FROM entity_match WHERE mention_id IS NULL AND status = 'PENDING' AND normalized_value IS NOT NULL "
                    "GROUP BY 1 ORDER BY count(*) DESC LIMIT 5"
                )
            )
        ).all()
    ]
    for name in [*names, surname, "no such name zz"]:
        await _same(pair, "name_group", name=name, dataset_id=None)
        await _same(pair, "name_group", name=name, dataset_id=dataset_id)


async def test_entity_matches(backends):
    session, pair = backends["session"], backends["entity_match"]
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM mention GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (provisional,) = await _one(
        session, "SELECT provisional_entity_id FROM entity_match WHERE provisional_entity_id IS NOT NULL LIMIT 1"
    )
    group = await _one(
        session,
        "SELECT dataset_id, normalized_value FROM entity_match WHERE mention_id IS NULL AND normalized_value IS NOT NULL LIMIT 1",
    )
    for params in _cases({}, {"status": None, "sort_by": "date_created"}):
        await _same(
            pair, "list_matches", request=EntityMatchSearchParameters(dataset_ids=[dataset_id], limit=30, **params)
        )
    for params in _cases({}, {"include_provisional_entities": True}):
        await _same(
            pair, "list_match_groups", request=EntityMatchSearchParameters(dataset_ids=[dataset_id], limit=15, **params)
        )
    await _same(pair, "list_for_provisional", provisional_entity_id=provisional)
    await _same(pair, "list_for_name_group", dataset_id=group.dataset_id, normalized_value=group.normalized_value)
    names = [
        r[0]
        for r in (
            await session.execute(
                text(
                    "SELECT DISTINCT normalized_value FROM entity_match WHERE mention_id IS NULL AND status = 'PENDING' AND normalized_value IS NOT NULL LIMIT 20"
                )
            )
        ).all()
    ]
    await _same(pair, "pending_resolutions", dataset_id=dataset_id, names=names)


async def test_relationships(backends):
    session, pair = backends["session"], backends["graph"]
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM mention GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (top,) = await _one(
        session, "SELECT src_entity_id FROM entity_relationship GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    for params in _cases({"entity_id": top}, {"dataset_id": dataset_id, "relationship_type": "emailed"}):
        await _same(pair, "list_relationships", request=RelationshipSearchParameters(limit=40, **params))


async def test_files(backends):
    session, pair = backends["session"], backends["file"]
    (dataset_id,) = await _one(session, "SELECT dataset_id FROM file GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    (parent_id,) = await _one(
        session, "SELECT parent_id FROM file WHERE parent_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (file_id, sha256) = await _one(session, f"SELECT id, sha256 FROM file WHERE dataset_id = '{dataset_id}' LIMIT 1")
    await _same(pair, "get_file_by_id", file_id=file_id)
    await _same(pair, "list_children", parent_id=parent_id)
    await _same(pair, "sha256s_in_datasets", sha256s=[sha256, "missing"], dataset_ids=[dataset_id])
    for scope in (None, [dataset_id]):
        await _same(pair, "source_facets", dataset_ids=scope)
        await _same(pair, "common_folder", dataset_ids=scope)
        await _same(pair, "searchable_coverage", dataset_ids=scope)
    root = await pair[0].common_folder(dataset_ids=[dataset_id])
    await _same(pair, "folder_summary", dataset_ids=[dataset_id], path=root)
    listing = await pair[0].folder_summary(dataset_ids=[dataset_id], path=root)
    deeper = listing.folders[0].path if listing.folders else root
    await _same(pair, "folder_summary", dataset_ids=[dataset_id], path=deeper)
    for params in _cases(
        {}, {"name": "re_"}, {"filetype_groups": ["email"], "filetypes": ["EML"]}, {"path_prefix": deeper}
    ):
        await _same(pair, "find_files", dataset_ids=[dataset_id], limit=30, **params)
    for path in (None, root, deeper):
        for sort_by in FileInstanceSortField:
            request = FileBrowserRequest(path=path, sort_by=sort_by, limit=40)
            await _same(pair, "browse_directory", dataset_id=dataset_id, req=request)
        await _same(
            pair,
            "browse_directory",
            dataset_id=dataset_id,
            req=FileBrowserRequest(path=path, query="pdf", page=2, limit=10),
        )


async def test_extracted_text(backends):
    session, pair = backends["session"], backends["extracted_text"]
    email = await _one(
        session,
        "WITH biggest AS (SELECT metadata->>'conversation_id' AS conversation FROM file "
        "WHERE metadata ? 'conversation_id' GROUP BY 1 ORDER BY count(*) DESC LIMIT 1) "
        "SELECT f.id AS file_id, f.metadata->>'meaningful_hash' AS hash, b.conversation, f.dataset_id "
        "FROM file f JOIN biggest b ON f.metadata->>'conversation_id' = b.conversation "
        "WHERE f.text_id IS NOT NULL ORDER BY f.id LIMIT 1",
    )
    (ocr,) = await _one(
        session,
        "SELECT f.id FROM extracted_text t JOIN file f ON f.text_id = t.id WHERE t.extractor = 'pyocr' LIMIT 1",
    )
    await _same(pair, "get_by_file_id", file_id=email.file_id)
    await _same(pair, "get_by_file_id", file_id=ocr)
    for scope in (None, frozenset({email.dataset_id})):
        await _same(
            pair,
            "get_email_copies",
            meaningful_hash=email.hash or "no-such-hash",
            exclude_file_id=email.file_id,
            dataset_ids=scope,
        )
        await _same(
            pair,
            "get_conversation_emails",
            conversation_id=email.conversation,
            file_id=email.file_id,
            dataset_ids=scope,
        )
    sent = await _one(
        session,
        f"SELECT (metadata->>'date_sent')::timestamptz AS date_sent FROM file WHERE id = '{email.file_id}'",
    )
    if sent.date_sent:
        await _same(
            pair,
            "get_subject_candidates",
            subject_key="re",
            file_id=email.file_id,
            date_from=sent.date_sent - timedelta(days=30),
            date_to=sent.date_sent + timedelta(days=30),
            dataset_id=email.dataset_id,
        )


async def test_images(backends):
    from cipher.schemas.content.image import (
        BaseImageSearchParameters,
        ImageSimilaritySearchRequest,
        ImageSortField,
    )

    session, pair = backends["session"], backends["image"]
    (dataset_id,) = await _one(
        session,
        "SELECT f.dataset_id FROM file f JOIN image i ON i.id = f.sha256 GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    (image_id, file_id) = await _one(
        session,
        "SELECT i.id, min(f.id) FROM image i JOIN file f ON f.sha256 = i.id GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    tagged = await _one(session, "SELECT tag FROM tag WHERE target_type = 'content' AND score IS NOT NULL LIMIT 1")
    for method, kwargs in (
        ("get_image_by_id", {"image_id": image_id}),
        ("get_image_by_file_id", {"file_id": file_id}),
        ("get_files_for_image", {"image_id": image_id}),
        ("get_image_uri", {"image_id": image_id}),
        ("get_embedding_by_image_id", {"image_id": image_id}),
        ("get_filetypes", {}),
        ("get_filetypes", {"datasets": [dataset_id]}),
        ("capture_months", {"datasets": None}),
        ("capture_months", {"datasets": [dataset_id]}),
    ):
        await _same(pair, method, **kwargs)
    searches: list[dict[str, Any]] = [
        {},
        {"datasets": [dataset_id], "filetypes": ["jpg", "JPEG"]},
        {"sort_order": "asc", "page": 2},
    ]
    if tagged:
        for is_verified in (None, True, False):
            searches.append(
                {
                    "tags": [tagged.tag],
                    "is_verified": is_verified,
                    "min_tag_score": 0.2,
                    "sort_by": ImageSortField.TAG_SCORE,
                }
            )
        searches.append({"negative_tags": [tagged.tag], "min_tag_score": 0.2})
    await _same(pair, "get_tags")
    await _same(pair, "get_tags", datasets=[dataset_id])
    for params in searches:
        await _same(pair, "search_images", request=BaseImageSearchParameters(limit=30, **params))
    embedding = await pair[0].get_embedding_by_image_id(image_id)
    for params in _cases({}, {"min_similarity": 0.6}, {"datasets": [dataset_id], "sort_by": ImageSortField.DATE_TAKEN}):
        request = ImageSimilaritySearchRequest(embedding=embedding, limit=25, **params)
        if request.sort_by == ImageSortField.SIMILARITY:
            await _neighbours(pair, "search_similar_images", request=request)
        else:
            await _close(pair, "search_similar_images", request=request)


async def test_faces_and_persons(backends):
    from cipher.schemas.identity.face import BaseFaceSearchParameters, FaceIdKnnSearchRequest, FaceSortField
    from cipher.schemas.identity.face_match import FaceMatchSearchParameters
    from cipher.schemas.identity.person import PersonSearchParameters, PersonSortField

    session, faces = backends["session"], backends["face"]
    (face_id, image_id) = await _one(
        session, "SELECT id, image_id FROM face WHERE embedding IS NOT NULL ORDER BY id LIMIT 1"
    )
    (person_id,) = await _one(
        session, "SELECT person_id FROM face WHERE is_representative GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (dataset_id,) = await _one(
        session,
        "SELECT f.dataset_id FROM file f JOIN face fa ON fa.image_id = f.sha256 GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    await _same(faces, "get_face_by_id", face_id=face_id)
    await _same(faces, "get_face_uri", face_id=face_id)
    await _same(faces, "get_image_ids", face_ids=[face_id, "missing"])
    await _same(faces, "get_representative_faces", person_id=person_id)
    for params in _cases(
        {},
        {"datasets": [dataset_id], "sort_by": FaceSortField.DATE_CREATED},
        {"unassigned_only": True, "min_size": 40, "min_quality": 0.3},
        {"person_ids": [person_id]},
        {"rejected_only": True},
        {"image_id": image_id},
    ):
        await _same(faces, "search_faces", request=BaseFaceSearchParameters(limit=40, **params))
    for params in _cases({}, {"min_similarity": 0.4}, {"unassigned_only": True}):
        await _neighbours(
            faces, "search_similar_faces", request=FaceIdKnnSearchRequest(face_id=face_id, limit=30, **params)
        )
    matches = backends["face_match"]
    (match_id,) = await _one(session, "SELECT id FROM face_match LIMIT 1")
    await _same(matches, "get_match_by_id", match_id=match_id)
    for params in _cases({}, {"status": "pending"}, {"person_id": person_id, "sort_by": "date_created"}):
        await _same(matches, "list_matches", request=FaceMatchSearchParameters(limit=30, **params))
    persons = backends["person"]
    await _same(persons, "get_person_by_id", person_id=person_id)
    for params in _cases({}, {"query": "a"}, {"unnamed": True}, {"unnamed": False, "sort_by": PersonSortField.NAME}):
        await _same(persons, "search_persons", request=PersonSearchParameters(limit=30, **params))
    await _close(persons, "suggest_merge_candidates", person_id=person_id, min_similarity=0.2, limit=8)


async def test_relationship_review(backends):
    from cipher.schemas.graph.entity_relationship import RelationshipCandidateSearchParameters
    from cipher.schemas.graph.mention_relationship import EmailSignatureSearchParameters

    session, candidates = backends["session"], backends["relationship_candidate"]
    candidate = await _one(session, "SELECT id, src_entity_id, dataset_id FROM entity_relationship_candidate LIMIT 1")
    if candidate:
        await _same(candidates, "get_by_id", candidate_id=candidate.id)
        for params in _cases(
            {},
            {"entity_id": candidate.src_entity_id},
            {"dataset_id": candidate.dataset_id, "status": "pending"},
            {"sort_order": "asc"},
        ):
            await _same(
                candidates, "list_candidates", request=RelationshipCandidateSearchParameters(limit=30, **params)
            )
    relations = backends["mention_relationship"]
    (file_id,) = await _one(
        session,
        "SELECT file_id FROM mention_relationship WHERE extractor = 'signature' GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    (relation_id,) = await _one(session, "SELECT id FROM mention_relationship LIMIT 1")
    await _same(relations, "list_for_file", file_id=file_id)
    await _same(relations, "get_view", relation_id=relation_id)
    await _same(relations, "get_email_signature", file_id=file_id)
    for params in _cases({}, {"is_pending": True}, {"query": "inc"}, {"page": 2}):
        await _same(relations, "list_email_signatures", params=EmailSignatureSearchParameters(limit=20, **params))
    edge = await _one(
        session,
        "SELECT s.entity_id AS src, d.entity_id AS dst, r.relationship_type FROM mention_relationship r "
        "JOIN mention s ON s.id = r.src_mention_id JOIN mention d ON d.id = r.dst_mention_id "
        "WHERE s.entity_id IS NOT NULL AND d.entity_id IS NOT NULL LIMIT 1",
    )
    if edge:
        from cipher.schemas.graph.ontology import RelationshipType

        await _same(
            relations,
            "evidence_for",
            src_entity_id=edge.dst,
            dst_entity_id=edge.src,
            relationship_type=RelationshipType[edge.relationship_type],
        )
    ids = [
        r[0] for r in (await session.execute(text("SELECT id FROM mention_relationship ORDER BY id LIMIT 12"))).all()
    ]
    await _same(relations, "evidence_for", mention_relationship_ids=ids)
    (sender,) = await _one(
        session,
        "SELECT metadata->'sent_from'->>'value' FROM file WHERE metadata ? 'sent_from' "
        "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    await _same(relations, "emails_from", addresses=[sender.upper()], limit=30)


async def test_name_suggestions(backends):
    session, pair = backends["session"], backends["name_suggestion"]
    unplaced = await pair[0].list_suggestions()
    await _same(pair, "list_suggestions")
    orgs = [
        r[0]
        for r in (
            await session.execute(text("SELECT id FROM entity WHERE entity_type = 'ORGANIZATION' LIMIT 200"))
        ).all()
    ]
    await _same(pair, "list_suggestions", unit_ids=set(orgs))
    if unplaced:
        await _same(pair, "list_suggestions", dataset_ids=[unplaced[0].dataset_id])


async def test_events(backends):
    from cipher.schemas.graph.event import EventSearchParameters, EventSortField

    session, pair = backends["session"], backends["event"]
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM event GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    (event_id,) = await _one(
        session, "SELECT event_id FROM event_participant GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    who = await _one(
        session,
        "SELECT entity_id, raw_name FROM event_participant WHERE entity_id IS NOT NULL AND raw_name IS NOT NULL LIMIT 1",
    )
    for method in ("get_event", "get_event_with_links", "list_participants", "list_places"):
        await _same(pair, method, event_id=event_id)
    searches: list[dict[str, Any]] = [
        {},
        {"dataset_ids": [dataset_id], "sort_by": EventSortField.TITLE, "sort_order": "asc"},
        {"sort_by": EventSortField.EVENT_TYPE, "page": 2},
        {"sort_by": EventSortField.STATUS},
        {"query": "meet"},
        {"participant_entity_ids": [who.entity_id]},
        {"participant_names": [who.raw_name[:4]]},
        {"place_names": ["a"]},
        {"is_verified": False, "min_confidence": 0.5},
    ]
    for params in searches:
        await _same(pair, "list_events", params=EventSearchParameters(limit=30, **params))
    await _same(pair, "calendar_events", params=EventSearchParameters(dataset_ids=[dataset_id]))
    for scope in ({}, {"dataset_ids": [dataset_id]}):
        await _same(pair, "month_counts", **scope)
        for q in (None, "a"):
            for method in ("list_category_values", "list_tag_values", "list_participant_options", "list_place_options"):
                await _same(pair, method, q=q, limit=20, **scope)


async def test_locations(backends):
    from cipher.schemas.graph.location import LocationQuery

    session, pair = backends["session"], backends["location"]
    (location_id,) = await _one(session, "SELECT id FROM location LIMIT 1")
    await _same(pair, "get_location", location_id=location_id)
    await _same(pair, "get_categories")
    for params in _cases({}, {"bbox": (-125.0, 24.0, -66.0, 50.0)}, {"limit": 50, "page": 2}):
        await _same(pair, "query_locations", query=LocationQuery(**params))
    files = [
        r[0]
        for r in (await session.execute(text("SELECT file_id FROM location WHERE file_id IS NOT NULL LIMIT 50"))).all()
    ]
    await _same(pair, "image_ids_for_files", file_ids=files)


async def test_tables_tags_and_history(backends):
    from cipher.schemas.interaction.tag import TagTargetType

    session = backends["session"]
    tables = backends["table_mapping"]
    mapping = await _one(session, "SELECT id, dataset_id FROM table_mapping LIMIT 1")
    if mapping:
        await _same(tables, "detail", mapping_id=mapping.id)
        await _same(tables, "list_summaries", dataset_ids=None)
        await _same(tables, "list_summaries", dataset_ids=[mapping.dataset_id])
        (sha256,) = await _one(session, "SELECT sha256 FROM file WHERE table_sheets IS NOT NULL LIMIT 1")
        await _same(tables, "for_table", sha256=sha256, dataset_ids=None)
        await _same(tables, "for_table", sha256=sha256, dataset_ids=[mapping.dataset_id], dataset_id=mapping.dataset_id)
    tags = backends["tag"]
    target = await _one(
        session, "SELECT target_type, target_id, tag FROM tag GROUP BY 1, 2, 3 ORDER BY count(*) DESC LIMIT 1"
    )
    target_type = TagTargetType[target.target_type]
    (user_id,) = await _one(session, 'SELECT id FROM "user" LIMIT 1')
    await _same(tags, "list_for_target", target_type=target_type, target_id=target.target_id)
    await _same(
        tags,
        "label_authors",
        target_type=target_type,
        target_ids=[target.target_id],
        tag=target.tag,
        exclude_user_id="nobody",
    )
    for query in (None, "a"):
        await _same(tags, "names", target_type=target_type, query=query)
    await _same(tags, "stats", user_id=user_id)
    records = backends["search_record"]
    record = await _one(
        session, "SELECT id, user_id FROM search ORDER BY parent_id IS NULL, date_last_run DESC LIMIT 1"
    )
    if record:
        for method in ("get", "trail", "get_ai"):
            await _same(records, method, search_id=record.id)
        for saved in (None, True, False):
            await _same(records, "history", user_id=record.user_id, saved=saved, limit=10)


async def test_comments(backends):
    from cipher.datastores.elasticsearch.repositories.comment import COMMENT_PROJECTION
    from cipher.datastores.elasticsearch.sync import sync
    from cipher.datastores.postgres.repositories.comment import PostgresCommentRepository
    from cipher.schemas.interaction.comment import CommentableType, CommentCreate

    session, pair, client = backends["session"], backends["comment"], backends["client"]
    (user_id,) = await _one(session, 'SELECT id FROM "user" LIMIT 1')
    target = "es-read-model-comment-test"
    writer = PostgresCommentRepository(session=session)
    added = [
        await writer.add_comment(
            CommentCreate(
                content=f"note {n}", commentable_type=CommentableType.DATASET, commentable_id=target, user_id=user_id
            )
        )
        for n in range(2)
    ]
    try:
        await sync(session, client, COMMENT_PROJECTION, refresh="wait_for")
        await _same(pair, "get_comments", commentable_type=CommentableType.DATASET, commentable_id=target)
        await _same(pair, "get_comment_by_id", comment_id=added[0].id)
    finally:
        await writer.delete_by_commentable(CommentableType.DATASET, target)
        await sync(session, client, COMMENT_PROJECTION, reconcile=True, refresh="wait_for")


async def test_users_and_datasets(backends):
    from cipher.schemas.ingestion.dataset import DatasetSortField, DatasetsRequest, DatasetStatsRequest
    from cipher.schemas.ingestion.user import UsersRequest

    session = backends["session"]
    users, datasets, profiles = backends["user"], backends["dataset"], backends["dataset_profile"]
    (user_id,) = await _one(session, 'SELECT id FROM "user" LIMIT 1')
    (dataset_id,) = await _one(session, "SELECT dataset_id FROM file GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    user = await users[0].get_by_id(user_id)
    await _same(users, "get_by_id", user_id=user_id)
    await _same(users, "list_users", request=UsersRequest())
    await _same(users, "list_users", request=UsersRequest(query="a"))
    await _same(users, "get_dataset_ids", user_id=user_id)
    await _same(users, "get_dataset_users", dataset_id=dataset_id)
    await _same(users, "get_selected_dataset_ids", user=user)
    await _same(datasets, "get_dataset_by_id", dataset_id=dataset_id)
    for sort_by in DatasetSortField:
        await _same(datasets, "get_datasets", request=DatasetsRequest(sort_by=sort_by))
    await _same(datasets, "get_datasets", request=DatasetsRequest(query="a"), accessible_ids=[dataset_id])
    for granularity in ("day", "month"):
        await _same(
            datasets, "get_dataset_stats", dataset_id=dataset_id, request=DatasetStatsRequest(granularity=granularity)
        )
    await _same(
        datasets, "get_dataset_stats", dataset_id=dataset_id, request=DatasetStatsRequest(filetype_group="email")
    )
    await _same(datasets, "get_staging_summary", dataset_id=dataset_id)
    await _same(profiles, "get_merged", dataset_ids=None)
    await _same(profiles, "get_merged", dataset_ids=[dataset_id])


async def test_global_search(backends):
    session, pair = backends["session"], backends["global_search"]
    (dataset_id,) = await _one(session, "SELECT dataset_id FROM file GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    for query in ("re", "invoice", "x_"):
        await _same(pair, "files_by_name", query=query, dataset_ids=None)
        await _same(pair, "files_by_name", query=query, dataset_ids=[dataset_id], filetype_groups=["email"], cap=5)
        await _same(pair, "places_by_name", query=query)
        await _same(pair, "files_by_name", query=query, dataset_ids=None, offset=5)
        await _same(pair, "places_by_name", query=query, offset=3)


async def _dataset_with_most_mentions(session) -> str:
    """The dataset with the most mentions -- the one every comparison runs on."""
    (dataset_id,) = await _one(
        session, "SELECT unnest(dataset_ids) FROM mention GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
    )
    return dataset_id


async def _top_person_name(session, dataset_id: str) -> str:
    """The dataset's most-mentioned two-word person name -- tests never hardcode names from real data."""
    (name,) = await _one(
        session,
        f"SELECT normalized_value FROM mention WHERE dataset_ids @> ARRAY['{dataset_id}'] AND entity_type = 'PERSON' "
        "AND normalized_value LIKE '% %' GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    return name


async def test_entity_dossier_and_organizations(backends):
    from cipher.schemas.graph.entity import RelatedEntitySearchParameters, RelatedEntitySort
    from cipher.schemas.graph.ontology import EntityType
    from cipher.schemas.graph.organization import OrganizationPeopleParameters, OrganizationPeopleSortField

    session, pair = backends["session"], backends["entity"]
    dataset_id = await _dataset_with_most_mentions(session)
    ids = (
        (
            await session.execute(
                text(
                    "(SELECT entity_id FROM mention WHERE dataset_ids @> ARRAY[CAST(:d AS text)] AND entity_id IS NOT NULL "
                    "GROUP BY 1 ORDER BY count(*) DESC LIMIT 3) "
                    "UNION ALL (SELECT entity_id FROM selector WHERE dataset_ids @> ARRAY[CAST(:d AS text)] ORDER BY entity_id LIMIT 1)"
                ),
                {"d": dataset_id},
            )
        )
        .scalars()
        .all()
    )
    for entity_id in ids:
        await _same(pair, "get_profile", entity_id=entity_id)
        for params in (
            RelatedEntitySearchParameters(sort=RelatedEntitySort.RECENT, limit=20),
            RelatedEntitySearchParameters(direction="in", page=2, limit=5),
            RelatedEntitySearchParameters(exclude_entity_type=EntityType.SELECTOR, limit=10),
        ):
            await _same(pair, "list_related", entity_id=entity_id, params=params)
        await _same(pair, "list_selectors", entity_id=entity_id, page=1, limit=5)
    organizations = (
        (
            await session.execute(
                text(
                    "SELECT dst_entity_id FROM entity_relationship WHERE dataset_ids @> ARRAY[CAST(:d AS text)] "
                    "AND relationship_type IN ('SUB_ORG_OF', 'EMPLOYED_BY', 'MEMBER_OF') GROUP BY 1 ORDER BY count(*) DESC LIMIT 3"
                ),
                {"d": dataset_id},
            )
        )
        .scalars()
        .all()
    )
    for organization in organizations:
        await _same(pair, "organization_structure", entity_id=organization)
        for scope in (None, [dataset_id]):
            await _same(pair, "organization_tree", entity_id=organization, dataset_ids=scope)
            await _same(pair, "organization_suggestions", entity_id=organization, dataset_ids=scope)
        for params in (
            OrganizationPeopleParameters(),
            OrganizationPeopleParameters(include_sub_units=True, sort_by=OrganizationPeopleSortField.MENTION_COUNT),
            OrganizationPeopleParameters(dataset_ids=[dataset_id], sort_by=OrganizationPeopleSortField.MENTION_COUNT),
        ):
            await _same(pair, "organization_people", entity_id=organization, request=params)


async def test_mention_evidence_and_email_counts(backends):
    from datetime import date

    from cipher.schemas.content.email import EmailCountGroupBy, EmailCountRequest

    session, pair = backends["session"], backends["mention"]
    dataset_id = await _dataset_with_most_mentions(session)
    selectors = (
        (
            await session.execute(
                text(
                    "SELECT entity_id FROM mention WHERE dataset_ids @> ARRAY[CAST(:d AS text)] AND selector_type = 'EMAIL' "
                    "AND field_path LIKE 'header.%' AND entity_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 6"
                ),
                {"d": dataset_id},
            )
        )
        .scalars()
        .all()
    )
    await _same(pair, "selector_evidence", selector_ids=selectors)
    for name in (await _top_person_name(session, dataset_id), "amazon"):
        await _same(pair, "header_addresses_for_name", name=name, dataset_id=dataset_id)
    (sender,) = await _one(
        session,
        f"SELECT m.entity_id FROM mention m JOIN entity e ON e.id = m.entity_id WHERE m.dataset_ids @> ARRAY['{dataset_id}'] "
        "AND m.field_path LIKE 'header.from%' AND e.entity_type = 'PERSON' GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    for extra in _cases({}, {"sent_from": [sender]}, {"sent_to": [sender], "date_from": date(2015, 1, 1)}):
        for group_by in EmailCountGroupBy:
            request = EmailCountRequest(dataset_ids=[dataset_id], group_by=group_by, limit=15, **extra)
            await _same(pair, "count_emails", request=request)


async def test_chunk_filters(backends):
    from cipher.datastores.elasticsearch.repositories.chunk_retrieval import ElasticsearchChunkRetrievalRepository
    from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
    from cipher.schemas.content.search import ChunkFilters, RetrievalMode, RetrievalQuery

    session = backends["session"]
    postgres = PostgresChunkRetrievalRepository(session=session)
    elasticsearch = ElasticsearchChunkRetrievalRepository(client=backends["client"], session=session)
    dataset_id = await _dataset_with_most_mentions(session)
    (entity_id,) = await _one(
        session,
        f"SELECT entity_id FROM mention WHERE dataset_ids @> ARRAY['{dataset_id}'] AND chunk_id IS NOT NULL "
        "AND entity_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 1",
    )
    for filters in _cases(
        {},
        {"entity_ids": [entity_id]},
        {"entity_types": ["person"]},
        {"entity_groups": [[entity_id]]},
        {"sent_from": [entity_id]},
        {"sent_from": [entity_id], "sent_to": [entity_id]},
        {"exclude_source_tags": ["promotions"]},
        {"mention_values": [(await _top_person_name(session, dataset_id)).split()[-1]]},
        {"filetype_group": "email", "message_states": ["sent"]},
    ):
        query = RetrievalQuery(
            mode=RetrievalMode.KEYWORD, text="", filters=ChunkFilters(dataset_ids=[dataset_id], **filters)
        )
        expected, found = await postgres.search(query), await elasticsearch.search(query)
        assert expected.total == found.total, filters
