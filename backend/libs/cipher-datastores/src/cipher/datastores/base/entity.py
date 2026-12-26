"""Entity reads and writes the API uses, independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from cipher.schemas.graph.entity import (
    Entity,
    EntityAttributeValues,
    EntityBreakdown,
    EntityCreate,
    EntityProfile,
    EntitySearchParameters,
    EntitySearchResult,
    EntityUpdate,
    PaginatedEntitiesResponse,
    PaginatedLinkedSelectorsResponse,
    PaginatedRelatedEntitiesResponse,
    RelatedEntitySearchParameters,
    RestrictedEvidence,
)
from cipher.schemas.graph.entity_match import NameElsewhere
from cipher.schemas.graph.location import LocationCreate, LocationUpdate
from cipher.schemas.graph.ontology import EntityType, SelectorSubtype, SelectorType
from cipher.schemas.graph.organization import (
    MovePeopleResult,
    OrganizationCreate,
    OrganizationPeopleParameters,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    OrganizationUpdate,
    PaginatedOrganizationPeople,
)
from cipher.schemas.graph.selector import OwnedSelector, SelectorCreate, SelectorUpdate
from cipher.schemas.graph.vehicle import VehicleUpdate
from cipher.schemas.interaction.tag import TagSource


@dataclass
class Removed:
    """Ids of the rows deleted and of the shared ones that only left some datasets."""

    deleted: list[str] = field(default_factory=list)
    detached: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        """Whether any row was deleted or detached."""
        return bool(self.deleted or self.detached)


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

    @abstractmethod
    async def same_name_elsewhere(
        self, *, dataset_id: str, names: list[str], readable: list[str] | None, limit: int = 3
    ) -> dict[str, list[NameElsewhere]]:
        """Per full name, entities only in other datasets (`readable`; None: all) with that exact name, verified first.

        Name matching resolves within a dataset; these are suggestions across datasets, so only full names count
        (two or more tokens, none an initial) and only an exact transliterated or reordered match.
        """

    @abstractmethod
    async def restricted_evidence(self, entity_id: str, *, readable: list[str]) -> list[RestrictedEvidence]:
        """Evidence about the entity held only by datasets outside `readable`: counts and discoverable datasets only."""

    @abstractmethod
    async def create_entity(
        self,
        entity: EntityCreate,
        detail: OrganizationCreate | LocationCreate | SelectorCreate | None = None,
        *,
        source: TagSource | None = None,
    ) -> Entity:
        """Create an entity node plus its type-specific detail row in one transaction.

        Its `tags` (and a location detail's) are recorded as `source`'s decision -- required when there are any.
        """

    @abstractmethod
    async def update_entity(self, entity_id: str, data: EntityUpdate, *, user_id: str) -> Entity | None:
        """Patch an entity node; a `tags` list is recorded as `user_id`'s edit."""

    @abstractmethod
    async def add_event(self, event_id: str) -> Entity:
        """Add an event to the graph: an `event` entity sharing the event's id. Adding it twice is a no-op.

        Raises:
            EntityNotFoundError: if there is no such event.
        """

    @abstractmethod
    async def remove_event(self, event_id: str) -> Removed:
        """Take an event out of the graph (its entity node); the event itself is kept."""

    @abstractmethod
    async def delete_entity(self, entity_id: str) -> Removed:
        """Delete an entity node (detail rows, mentions, and edges cascade or null out) and its tags.

        One another dataset also holds only leaves the caller's datasets (`delete_or_detach`).
        """

    @abstractmethod
    async def attach_to_dataset(self, *, entity_ids: list[str], dataset_id: str) -> int:
        """Add a dataset or deck to these entities (the ones the caller can see). Returns how many were added."""

    @abstractmethod
    async def detach_from_dataset(self, entity_id: str, *, dataset_id: str) -> bool:
        """Take a dataset or deck off an entity; False when it has mentions there (unresolve those first).

        Raises:
            EntityNotFoundError: if the entity doesn't exist or the caller can't see it.
        """

    @abstractmethod
    async def attribute_values(self, entity_id: str) -> list[EntityAttributeValues]:
        """Each attribute the data gives the entity (not its name), its values by evidence, and any conflict."""

    @abstractmethod
    async def same_phone(self, entity_id: str, *, min_digits: int = 7) -> list[Entity]:
        """Other phone selectors that are this number written differently: with or without its country code.

        `normalize_phone` keeps a number's national digits when the text doesn't state its country
        (`2158952372`), so the same phone can also exist as `+12158952372`. Matches either way round on
        the trailing digits (at least `min_digits`); never guesses a country.
        """

    @abstractmethod
    async def get_or_create_selector(
        self,
        *,
        dataset_ids: list[str],
        selector_type: SelectorType,
        raw_value: str,
        normalized_value: str,
        selector_subtype: SelectorSubtype | None = None,
        region_hint: str | None = None,
        display_name: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> tuple[Entity, bool]:
        """Return the entity for a normalized selector value, creating it if absent.

        A selector is an exact key, so it is one entity shared by every dataset it is seen in: a hit gains
        `dataset_ids` (at least one) in its own. On a hit, new ``attributes`` keys are merged onto the detail.

        Returns (entity, created).

        Raises:
            ValueError: `dataset_ids` is empty.
        """

    @abstractmethod
    async def promote_entity(self, entity_id: str, *, reviewed_by: str | None = None) -> Entity | None:
        """Verify an entity: an analyst says it is real, so it is canonical and verified, keeping its id.

        A person becomes dataset-agnostic (one person across every dataset), gets a person page and
        becomes a merge target. Resolution never changes a verified entity.
        """

    @abstractmethod
    async def retype_entity(self, entity_id: str, entity_type: EntityType) -> dict[str, int] | None:
        """Change an auto-created entity's type (person / organization / location). None if it's missing.

        Its name mentions take the new type, its name keys are rebuilt, its detail row is swapped for
        the new type's, and edges the new type can't have (a person's
        `member_of` on an organization) are deleted.

        Raises:
            ValueError: if the entity isn't auto-created or the type is a selector.
        """

    @abstractmethod
    async def merge_entities(
        self, *, canonical_id: str, provisional_id: str, choices: dict[str, object] | None = None
    ) -> dict[str, int]:
        """Fold the provisional entity into the canonical one through the one merge (`fold_entity`).

        Returns per-table moved counts.

        Raises:
            ValueError: if the ids are equal, either entity is missing, or the types differ.
            MergeConflictError: a person's date of birth or sex differ and `choices` doesn't settle them.
        """

    @abstractmethod
    async def update_detail(
        self,
        entity_id: str,
        data: OrganizationUpdate | LocationUpdate | SelectorUpdate | VehicleUpdate,
    ) -> dict | None:
        """Patch the type-specific detail row for an entity, returning the fresh detail dict.

        Only organization / location / selector / vehicle details are editable here; person
        details are edited through the persons API.
        """

    @abstractmethod
    async def set_organization_parent(
        self, entity_id: str, parent_id: str | None, *, reviewed_by: str | None = None
    ) -> None:
        """Make `entity_id` a unit of `parent_id`: its one `sub_org_of` edge (None detaches it).

        The edge is the only record of the hierarchy. It is manual, in the unit's datasets, and replaces any
        earlier parent.

        Raises:
            ValueError: the unit or parent isn't an organization, they are the same, or the parent sits below it.
        """

    @abstractmethod
    async def move_people(
        self, relationship_ids: list[str], *, organization_id: str, reviewed_by: str | None
    ) -> MovePeopleResult:
        """Point people's `employed_by` / `member_of` links at `organization_id`, another organization in the same chart.

        The role and other attributes carry over and the mover is stamped as reviewer; sources keep showing
        because a link's evidence also counts mentions of its organization's parent organizations. A person who
        already holds the same link there keeps one link, the attributes combined.
        """

    @abstractmethod
    async def settle_parent_suggestions(self, entity_id: str, parent_id: str | None, *, reviewed_by: str) -> None:
        """An analyst placed `entity_id` by hand: its pending `sub_org_of` suggestions are answered.

        The one naming `parent_id` is confirmed, every other one rejected (None: top level, all rejected).
        """
