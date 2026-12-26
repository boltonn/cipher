"""Mention reads and writes the API uses, independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.content.email import EmailCountRequest, EmailCounts
from cipher.schemas.content.search import MentionTypeFacet
from cipher.schemas.graph.entity import EntitySortField
from cipher.schemas.graph.mention import (
    Mention,
    MentionCreate,
    MentionSearchParameters,
    MentionUpdate,
    NamedPersonFiles,
    NameGroupSummary,
    PaginatedEntitySourceFilesResponse,
    PaginatedMentionsResponse,
    PaginatedNameGroupFilesResponse,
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

    @abstractmethod
    async def add_mention(self, mention: MentionCreate, *, reviewed_by: str | None = None) -> Mention:
        """Insert a single analyst-drawn mention, replacing any mentions its span overlaps.

        A text span (`file_id` None) takes its text's datasets when none are given.
        """

    @abstractmethod
    async def attach_to_entity(self, mention_id: str, entity_id: str) -> None:
        """Resolve a mention to a canonical entity (an auto-created one it leaves empty goes)."""

    @abstractmethod
    async def set_name_group_ambiguous(
        self, *, dataset_id: str, normalized_value: str, is_ambiguous: bool, reviewed_by: str
    ) -> bool:
        """Mark a name group ambiguous, or reopen it; the analyst's decision outlasts resolution runs.

        Its mentions stay unresolved and its suggestions stay, so a mention can still be linked one at a time.
        Returns whether the name group exists.
        """

    @abstractmethod
    async def attach_names(
        self, *, dataset_id: str, normalized_value: str, entity_id: str, file_ids: list[str] | None = None
    ) -> int:
        """Resolve every unresolved `name` mention of one normalized value (in `file_ids`, if given) to an entity."""

    @abstractmethod
    async def delete_names(self, *, dataset_id: str, normalized_value: str, file_ids: list[str] | None = None) -> int:
        """Discard every unresolved `name` mention of one value (in `file_ids`, if given): 'not an entity'."""

    @abstractmethod
    async def rename_names(
        self, *, dataset_id: str, normalized_value: str, name: str, reviewed_by: str | None = None
    ) -> tuple[int, int]:
        """Cut every unresolved `name` mention of one value down to `name`, a part of what each one says.

        `Greg Wexley - Hilltop Boys` -> `Greg Wexley`: each mention keeps the matching part of its own
        surface text (its casing, its offsets) and moves to that part's name group. A text mention becomes
        analyst-authored like a single span edit; a header mention keeps its extractor so it still pairs
        with its address. Returns `(renamed, skipped)`; skipped mentions don't contain `name`.
        """

    @abstractmethod
    async def name_group_files(
        self,
        *,
        dataset_id: str,
        normalized_value: str,
        unclaimed: bool = False,
        named_entity_id: str | None = None,
        limit: int = 10,
        page: int = 1,
    ) -> PaginatedNameGroupFilesResponse:
        """Files holding a name group's unresolved mentions, most mentions first.

        Each carries the full person names in it that the name could stand for (`Daniel` -> Daniel
        Park named in that file). `unclaimed` leaves out the files where exactly one is named -- those
        are decided together per person (`name_group_named_people`); `named_entity_id` lists just one
        person's such files, to check them before deciding.
        """

    @abstractmethod
    async def name_group_named_people(self, *, dataset_id: str, normalized_value: str) -> list[NamedPersonFiles]:
        """Each person named in full in a one-word name's files, with the files where they are the only one.

        `Wexley` in 300 files, 180 of them also naming Greg Wexley and no other Wexley: one decision for
        those 180. Files naming two candidates are left to decide one by one.
        """

    @abstractmethod
    async def delete_by_entity(self, entity_id: str) -> int:
        """Discard every mention resolved to one entity (analyst marks the entity invalid)."""

    @abstractmethod
    async def update_mention(
        self, mention_id: str, data: MentionUpdate, *, reviewed_by: str | None = None
    ) -> Mention | None:
        """Patch a mention (analyst relabel/correction).

        A changed span or type makes it analyst-authored (`extractor = manual`) and flags its
        text as corrected; a moved span replaces any mentions it now overlaps.
        """

    @abstractmethod
    async def delete_mention(self, mention_id: str, *, reviewed_by: str | None = None) -> bool:
        """Delete a single mention by id (analyst says it isn't one), flagging its text as corrected."""
