from cipher.schemas.graph.ontology import (
    ENTITY_SOURCES,
    MENTION_SOURCES,
    RELATIONSHIP_SOURCES,
    EntitySource,
    MentionSource,
    RelationshipSource,
    build_ontology,
)


def test_every_source_has_a_label() -> None:
    assert set(ENTITY_SOURCES) == set(EntitySource)
    assert set(MENTION_SOURCES) == set(MentionSource)
    assert set(RELATIONSHIP_SOURCES) == set(RelationshipSource)


def test_ontology_serves_sources() -> None:
    ontology = build_ontology()
    assert {item.source for item in ontology.entity_sources} == set(EntitySource)
    assert {item.source for item in ontology.mention_sources} == set(MentionSource)
    assert {item.source for item in ontology.relationship_sources} == set(RelationshipSource)
