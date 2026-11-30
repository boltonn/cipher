"""Entity reads the API serves, independent of the backend that stores them.

Writes and processing (create, merge, promote, resolution candidates) stay on the Postgres class.
See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity import (
    Entity,
    EntityBreakdown,
    EntityProfile,
    EntitySearchParameters,
    EntitySearchResult,
    PaginatedEntitiesResponse,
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
        self, *, dataset_id: str | None, query: str, limit: int = 10, entity_type: EntityType | None = None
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
    async def list_related(
        self, entity_id: str, params: RelatedEntitySearchParameters
    ) -> PaginatedRelatedEntitiesResponse:
        """Paginated neighbours of an entity, each with its connecting edge."""

    @abstractmethod
    async def organization_structure(self, entity_id: str, *, limit: int = 200) -> OrganizationStructure:
        """Parent chain, sub-units, locations and people of an organization."""

    @abstractmethod
    async def organization_tree(self, entity_id: str) -> OrganizationTree:
        """The whole hierarchy `entity_id` belongs to, from its top-most ancestor, with people counts."""

    @abstractmethod
    async def organization_people(
        self, entity_id: str, request: OrganizationPeopleParameters
    ) -> PaginatedOrganizationPeople:
        """People on an organization unit (optionally every unit below it), one row per edge."""

    @abstractmethod
    async def organization_suggestions(self, entity_id: str, *, limit: int = 100) -> list[OrganizationSuggestion]:
        """Pending suggestions on this unit or anything below it, most confident first."""
