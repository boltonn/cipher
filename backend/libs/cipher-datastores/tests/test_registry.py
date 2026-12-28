import pytest
from pydantic import ValidationError

from cipher.datastores import registry
from cipher.datastores.base.entity import EntityRepository
from cipher.datastores.registry import Backend, DatastoreConfig, Support, implementation, planned, unsupported
from cipher.schemas._base.exceptions import BackendNotImplementedError


def test_every_postgres_class_path_imports():
    for name in registry.REPOSITORIES:
        if registry.support(name, Backend.POSTGRES) == Support.IMPLEMENTED:
            assert isinstance(implementation(name, Backend.POSTGRES), type), name


def test_every_implementation_subclasses_its_interface():
    for name, spec in registry.REPOSITORIES.items():
        if spec.interface is None:
            continue
        module_path, class_name = spec.interface.split(":")
        interface = getattr(__import__(module_path, fromlist=[class_name]), class_name)
        for backend in Backend:
            if registry.support(name, backend) == Support.IMPLEMENTED:
                try:
                    cls = implementation(name, backend)
                except ImportError:
                    continue  # optional client not installed here
                assert issubclass(cls, interface), f"{name} on {backend}"


@pytest.fixture
def planned_file(monkeypatch):
    """`file` as if Elasticsearch had not built it yet."""
    spec = registry.REPOSITORIES["file"]
    planned_spec = registry.RepositorySpec(
        interface=spec.interface, backends={**spec.backends, Backend.ELASTICSEARCH: Support.PLANNED}
    )
    monkeypatch.setitem(registry.REPOSITORIES, "file", planned_spec)


@pytest.mark.usefixtures("planned_file")
def test_planned_backend_raises_typed_error():
    with pytest.raises(BackendNotImplementedError) as caught:
        implementation("file", Backend.ELASTICSEARCH)
    assert caught.value.support == Support.PLANNED
    assert caught.value.repository == "file"


@pytest.mark.usefixtures("planned_file")
def test_check_lists_every_unimplemented_choice():
    problems = registry.check(DatastoreConfig(backend=Backend.POSTGRES, overrides={"file": Backend.ELASTICSEARCH}))
    assert problems == ["file: elasticsearch is planned, not implemented"]
    assert registry.check(DatastoreConfig()) == []
    assert registry.check(DatastoreConfig(overrides={"file": Backend.NEO4J})) == [
        "file: neo4j is unsupported, not implemented"
    ]


def test_unknown_override_is_rejected():
    with pytest.raises(ValidationError):
        DatastoreConfig(overrides={"entities": Backend.ELASTICSEARCH})


class ElasticsearchEntityRepository(EntityRepository):
    """Only the decorators matter here; the abstract methods are filled by `planned`."""


for _name in EntityRepository.__abstractmethods__:
    setattr(ElasticsearchEntityRepository, _name, planned(getattr(EntityRepository, _name)))
ElasticsearchEntityRepository.__abstractmethods__ = frozenset()


async def test_planned_method_raises_with_repository_backend_and_method():
    with pytest.raises(BackendNotImplementedError) as caught:
        await ElasticsearchEntityRepository().organization_tree("e1")
    assert (caught.value.repository, caught.value.backend, caught.value.method) == (
        "entity",
        "elasticsearch",
        "organization_tree",
    )
    assert str(caught.value) == "entity.organization_tree is planned on elasticsearch, not implemented"


async def test_unsupported_method_carries_its_reason():
    class Neo4jEntityMatchRepository:
        @unsupported(reason="review queues are lists, not traversals")
        async def list_matches(self): ...

    with pytest.raises(BackendNotImplementedError) as caught:
        await Neo4jEntityMatchRepository().list_matches()
    assert caught.value.repository == "entity_match"
    assert caught.value.support == Support.UNSUPPORTED
    assert caught.value.reason == "review queues are lists, not traversals"


async def test_elasticsearch_refuses_a_write_it_has_not_built():
    pytest.importorskip("elasticsearch")
    persons = implementation("person", Backend.ELASTICSEARCH)(client=None)
    with pytest.raises(BackendNotImplementedError) as caught:
        await persons.delete_person("p1")
    assert str(caught.value) == "person.delete_person is planned on elasticsearch, not implemented"
