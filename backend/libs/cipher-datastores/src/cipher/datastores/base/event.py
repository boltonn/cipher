"""Event reads and writes the API uses (the calendar, event list and filter options), independent of the backend.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.event import (
    Event,
    EventCreate,
    EventMonthCount,
    EventParticipantOption,
    EventPlaceOption,
    EventSearchParameters,
    EventUpdate,
    EventWithLinks,
    PaginatedEventsResponse,
)
from cipher.schemas.graph.event_participant import EventParticipant, EventParticipantCreate
from cipher.schemas.graph.event_place import EventPlace, EventPlaceCreate
from cipher.schemas.interaction.tag import TagSource


def ranked_options[O: (EventParticipantOption, EventPlaceOption)](options: list[O], limit: int) -> list[O]:
    """Linked and unresolved options together, most events first, then by name."""
    return sorted(options, key=lambda o: (-o.event_count, o.name.lower()))[:limit]


class EventRepository(ABC):
    """Events, their participants and places, and the values the filters offer."""

    @abstractmethod
    async def get_event(self, event_id: str) -> Event | None:
        """An event by id."""

    @abstractmethod
    async def get_event_with_links(self, event_id: str) -> EventWithLinks | None:
        """An event with its participants and places."""

    @abstractmethod
    async def list_events(self, params: EventSearchParameters) -> PaginatedEventsResponse:
        """Events by filters, sorted and paginated."""

    @abstractmethod
    async def calendar_events(self, params: EventSearchParameters) -> list[Event]:
        """Every matching event, by start (no paging, capped at 2000)."""

    @abstractmethod
    async def month_counts(self, *, dataset_ids: list[str] | None = None) -> list[EventMonthCount]:
        """Events per start month (UTC), ascending."""

    @abstractmethod
    async def list_participants(self, event_id: str) -> list[EventParticipant]:
        """An event's participants, oldest first."""

    @abstractmethod
    async def list_places(self, event_id: str) -> list[EventPlace]:
        """An event's places, oldest first."""

    @abstractmethod
    async def list_category_values(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[str]:
        """Distinct source labels (iCalendar CATEGORIES) in use, containing `q`, alphabetically."""

    @abstractmethod
    async def list_tag_values(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[str]:
        """Distinct analyst tags in use, containing `q`, most used first."""

    @abstractmethod
    async def list_participant_options(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[EventParticipantOption]:
        """Who appears on events (linked entities and unresolved names), by event count."""

    @abstractmethod
    async def list_place_options(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[EventPlaceOption]:
        """Where events happen (linked locations and unresolved place text), by event count."""

    @abstractmethod
    async def add_event(self, payload: EventCreate, *, source: TagSource | None = None) -> Event:
        """Insert a single event row; any `tags` are recorded as `source`'s decision (required with tags)."""

    @abstractmethod
    async def update_event(self, event_id: str, data: EventUpdate, *, user_id: str) -> Event | None:
        """Patch an event row; a `tags` list is recorded as `user_id`'s edit."""

    @abstractmethod
    async def delete_event(self, event_id: str, *, user_id: str) -> bool:
        """Delete an event row (participant/place rows cascade)."""

    @abstractmethod
    async def delete_events(self, event_ids: list[str], *, user_id: str) -> int:
        """Mark events invalid: delete them (participant/place rows cascade). Returns how many went.

        An event another dataset also holds only leaves the caller's datasets, and so does its graph node
        (`delete_or_detach`).

        A source file tagged `event` that is left with no events gets a negative `event`
        label from `user_id` -- the analyst's verdict, newer than the extractor's, wins.
        """

    @abstractmethod
    async def add_participant(self, *, event_id: str, payload: EventParticipantCreate) -> EventParticipant:
        """Attach a person/organisation to an event."""

    @abstractmethod
    async def delete_participant(self, participant_id: str) -> bool:
        """Remove a participant row."""

    @abstractmethod
    async def add_place(self, *, event_id: str, payload: EventPlaceCreate) -> EventPlace:
        """Attach a place to an event."""

    @abstractmethod
    async def delete_place(self, place_id: str) -> bool:
        """Remove a place row."""
