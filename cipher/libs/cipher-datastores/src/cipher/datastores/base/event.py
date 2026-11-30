"""Event reads the API serves (the calendar, event list and filter options), independent of the backend.

Extraction, editing and linking participants and places stay on the Postgres class.
See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.event import (
    Event,
    EventMonthCount,
    EventParticipantOption,
    EventPlaceOption,
    EventSearchParameters,
    EventWithLinks,
    PaginatedEventsResponse,
)
from cipher.schemas.graph.event_participant import EventParticipant
from cipher.schemas.graph.event_place import EventPlace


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
