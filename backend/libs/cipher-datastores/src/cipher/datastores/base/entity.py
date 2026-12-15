"""Entity reads the API serves, independent of the backend that stores them.

Writes and processing (create, merge, promote, resolution candidates) stay on the Postgres class.
See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity import (
    Entity,
    EntityBreakdown,
    EntityProfile,
    EntitySearchParameters,
    EntitySearchResult,
    PaginatedEntitiesResponse,
    PaginatedLinkedSelectorsResponse,
    PaginatedRelatedEntitiesResponse,
    RelatedEntitySearchParameters,
)
from cipher.schemas.graph.ontology import EntityType, SelectorType
from cipher.schemas.graph.organization import (
    OrganizationPeopleParameters,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    PaginatedOrganizationPeople,
)
from cipher.schemas.graph.selector import OwnedSelector


def scope_tree(tree: OrganizationTree, *, in_scope: set[str], entity_id: str) -> OrganizationTree:
    """Units in scope plus every unit above one (and the opened unit and root), so the chart stays joined."""
    parents = {node.entity.id: node.parent_id for node in tree.nodes}
    kept: set[str] = set()
    for node_id in {*in_scope, entity_id, tree.root_id}:
        while node_id is not None and node_id not in kept:
            kept.add(node_id)
            node_id = parents.get(node_id)
    return tree.model_copy(update={"nodes": [node for node in tree.nodes if node.entity.id in kept]})


class EntityRepository(ABC):
    """Entity lookups, lists, search, dossier and organization structure."""

    @abstractmethod
    async def get_entity(self, entity_id: str) -> Entity | None:
        """An entity by id, with its selector type/subtype when it is a selector."""

    @abstractmethod
    async def list_entities(self, request: EntitySearchParameters) -> PaginatedEntitiesResponse:
        """Filtered, sorted, paginated entities."""

    @abstractmethod
    async def entity_breakdown(self, *, dataset_ids: list[str] | None = None) -> EntityBreakdown:
        """Entity counts by type, selector type and selector subtype (all datasets when none given)."""

    @abstractmethod
    async def search_by_name(
        self,
        *,
        dataset_id: str | None,
        query: str,
        limit: int = 10,
        entity_type: EntityType | None = None,
        exclude_selectors: bool = False,
    ) -> list[EntitySearchResult]:
        """Fuzzy name search, best match first."""

    @abstractmethod
    async def search_by_selector(
        self, *, dataset_id: str | None, normalized_value: str, selector_type: SelectorType | None = None
    ) -> Entity | None:
        """The selector entity with this normalized value, if any."""

    @abstractmethod
    async def owned_selectors(self, entity_ids: list[str]) -> list[OwnedSelector]:
        """Every selector linked by `has_selector` out of `entity_ids`."""

    @abstractmethod
    async def get_profile(self, entity_id: str) -> EntityProfile | None:
        """The entity dossier."""

    @abstractmethod
    async def list_selectors(self, entity_id: str, *, page: int, limit: int) -> PaginatedLinkedSelectorsResponse:
        """One page of the selectors linked to an entity, by name, with each one's usage counts."""

    @abstractmethod
    async def list_related(
        self, entity_id: str, params: RelatedEntitySearchParameters
    ) -> PaginatedRelatedEntitiesResponse:
        """Paginated neighbours of an entity, each with its connecting edge."""

    @abstractmethod
    async def organization_structure(self, entity_id: str, *, limit: int = 200) -> OrganizationStructure:
        """Parent chain, sub-units, locations and people of an organization."""

    @abstractmethod
    async def organization_tree(self, entity_id: str, *, dataset_ids: list[str] | None = None) -> OrganizationTree:
        """The hierarchy `entity_id` belongs to, from its top-most ancestor, with people counts.

        With `dataset_ids`, only units in those datasets (and the units above them) and edges found there.
        """

    @abstractmethod
    async def organization_people(
        self, entity_id: str, request: OrganizationPeopleParameters
    ) -> PaginatedOrganizationPeople:
        """People on an organization unit (optionally every unit below it), one row per edge."""

    @abstractmethod
    async def organization_suggestions(
        self, entity_id: str, *, dataset_ids: list[str] | None = None, limit: int = 100
    ) -> list[OrganizationSuggestion]:
        """Pending suggestions on this unit or anything below it (from `dataset_ids` when given), most confident first."""
