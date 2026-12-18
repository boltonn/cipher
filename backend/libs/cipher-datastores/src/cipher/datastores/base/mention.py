"""Mention reads the API serves, independent of the backend that stores them.

Writes and processing (extraction batches, attach, chunk assignment) stay on the Postgres class.
See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.content.email import EmailCountRequest, EmailCounts
from cipher.schemas.content.search import MentionTypeFacet
from cipher.schemas.graph.entity import EntitySortField
from cipher.schemas.graph.mention import (
    Mention,
    MentionSearchParameters,
    NameGroupSummary,
    PaginatedEntitySourceFilesResponse,
    PaginatedMentionsResponse,
    PaginatedUnresolvedNamesResponse,
    ResolvedName,
)
from cipher.schemas.graph.selector import HeaderAddress, SelectorEvidence


class MentionRepository(ABC):
    """Mention lookups, lists, name groups and the evidence behind selector links."""

    @abstractmethod
    async def get_mention(self, mention_id: str) -> Mention | None:
        """A mention by id."""

    @abstractmethod
    async def list_mentions(self, request: MentionSearchParameters) -> PaginatedMentionsResponse:
        """Filtered, sorted, paginated mentions."""

    @abstractmethod
    async def entity_sources(
        self, entity_id: str, *, dataset_ids: list[str] | None, page: int = 1, limit: int = 25
    ) -> PaginatedEntitySourceFilesResponse:
        """Every file holding evidence for an entity, whatever found it, newest content first."""

    @abstractmethod
    async def unresolved_name_group_page(
        self,
        *,
        dataset_ids: list[str],
        query: str | None = None,
        has_resolution: bool | None = None,
        entity_id: str | None = None,
        exclude_source_tags: list[str] | None = None,
        ambiguous: bool = False,
        min_mentions: int = 1,
        extractors: list[str] | None = None,
        sort_by: EntitySortField = EntitySortField.EVIDENCE,
        limit: int = 25,
        page: int = 1,
    ) -> PaginatedUnresolvedNamesResponse:
        """The Resolve queue: one row per unresolved name group, correspondents, then most files, then most mentions first.

        `ambiguous` lists the name groups marked ambiguous instead (left out otherwise); `min_mentions` leaves out
        smaller ones; `extractors` keeps names found by any of them (`mention.extractor`). `sort_by` `file_count` puts the most files first, `mention_count` the most mentions, `display_name` sorts
        by name.
        """

    @abstractmethod
    async def names_for_entity(self, entity_id: str, *, limit: int = 50) -> list[ResolvedName]:
        """Name groups resolved to an entity, most mentions first (`is_alias` left for the caller)."""

    @abstractmethod
    async def selector_evidence(self, selector_ids: list[str]) -> list[SelectorEvidence]:
        """Header usage and current owners of each selector."""

    @abstractmethod
    async def type_facets(self, *, dataset_ids: list[str] | None) -> list[MentionTypeFacet]:
        """Entity types (and selector types) mentioned in text, with how many texts mention each."""

    @abstractmethod
    async def count_emails(self, request: EmailCountRequest) -> EmailCounts:
        """Distinct emails matching `request`, bucketed by party or period."""

    @abstractmethod
    async def header_addresses_for_name(
        self, *, name: str, dataset_id: str | None, exclude_owner: str | None = None, limit: int = 6
    ) -> list[HeaderAddress]:
        """Email addresses seen in headers under a display name like `name`, with who owns each."""

    @abstractmethod
    async def name_group(
        self, *, name: str, dataset_id: str | None, candidate_limit: int = 5
    ) -> NameGroupSummary | None:
        """How a name is written across the data, resolved or not; None when the name is not in the data."""
