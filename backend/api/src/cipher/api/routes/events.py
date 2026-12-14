"""Events: the dated-occurrence surface.

Travel, lodging, reservations, meetings, gatherings, deliveries pulled from
documents or parsed from calendar attachments.
Feeds the calendar and table views. Events link to people via `event_participant`
(-> entity) and to places via `event_place` (-> location); each link carries
surface text until resolution runs.

Events are not graph nodes. `POST /events/{id}/graph` adds one: an `event` entity with the
event's id, joined to its resolved participants by `participant_in` (see docs/events.md).
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.datastores import EntityRepositoryDep, EventRepositoryDep
from cipher.api.deps.postgres import CommentDatastoreDep, EntityDatastoreDep, EventDatastoreDep
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.entity import Entity
from cipher.schemas.graph.event import (
    Event,
    EventCreate,
    EventIdsRequest,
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
from cipher.schemas.interaction.comment import CommentableType
from cipher.schemas.interaction.tag import TagSource

router = APIRouter(prefix="/events", tags=["events"])

_BY_ALIAS = {"response_model_by_alias": True}


@router.get("", summary="List events", response_model=PaginatedEventsResponse, **_BY_ALIAS)
async def list_events(
    params: Annotated[EventSearchParameters, Query()], datastore: EventRepositoryDep
) -> PaginatedEventsResponse:
    """List events, filtered by dataset, file, type, status, date range, participant, or place."""
    return await datastore.list_events(params)


@router.get("/calendar", summary="Events in a date window", response_model=list[Event], **_BY_ALIAS)
async def calendar_events(
    params: Annotated[EventSearchParameters, Query()], datastore: EventRepositoryDep
) -> list[Event]:
    """Every matching event whose `date_start` falls in [dateFrom, dateTo], ordered ascending (paging ignored)."""
    return await datastore.calendar_events(params)


@router.get("/months", summary="Event counts per month", response_model=list[EventMonthCount], **_BY_ALIAS)
async def event_months(
    datastore: EventRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> list[EventMonthCount]:
    """How many events start in each month, so the calendar can jump to months with data."""
    return await datastore.month_counts(dataset_ids=dataset_ids)


@router.get("/categories", summary="Distinct source labels in use", response_model=list[str])
async def category_values(
    datastore: EventRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    q: Annotated[str | None, Query(description="Substring filter")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[str]:
    """The raw iCalendar `CATEGORIES` values present on events, for the filter combobox."""
    return await datastore.list_category_values(dataset_ids=dataset_ids, q=q, limit=limit)


@router.get("/participants", summary="Participants on events", response_model=list[EventParticipantOption], **_BY_ALIAS)
async def participant_options(
    datastore: EventRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    q: Annotated[str | None, Query(description="Substring filter")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[EventParticipantOption]:
    """Linked entities (incl. provisional) and unresolved names on events, most events first."""
    return await datastore.list_participant_options(dataset_ids=dataset_ids, q=q, limit=limit)


@router.get("/places", summary="Places on events", response_model=list[EventPlaceOption], **_BY_ALIAS)
async def place_options(
    datastore: EventRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    q: Annotated[str | None, Query(description="Substring filter")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[EventPlaceOption]:
    """Linked locations and unresolved place text on events, most events first."""
    return await datastore.list_place_options(dataset_ids=dataset_ids, q=q, limit=limit)


@router.get("/tags", summary="Distinct tags in use", response_model=list[str])
async def tag_values(
    datastore: EventRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    q: Annotated[str | None, Query(description="Substring filter")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[str]:
    """Analyst `tags` present on events, most-used first -- powers tag-input suggestions."""
    return await datastore.list_tag_values(dataset_ids=dataset_ids, q=q, limit=limit)


@router.post("", summary="Create an event", response_model=Event, **_BY_ALIAS)
async def create_event(payload: EventCreate, user: CurrentUserDep, datastore: EventDatastoreDep) -> Event:
    """Record an event (analyst-authored, or written by an extraction pass); its tags are the user's."""
    return await datastore.add_event(payload, source=TagSource.user(user.id))


@router.post("/mark-invalid", summary="Mark events invalid", status_code=204)
async def mark_events_invalid(payload: EventIdsRequest, user: CurrentUserDep, datastore: EventDatastoreDep) -> Response:
    """Delete events that are not real; a source file left with none is tagged `event` negative by you."""
    await datastore.delete_events(payload.event_ids, user_id=user.id)
    return Response(status_code=204)


@router.get("/{event_id}", summary="Get an event", response_model=EventWithLinks, **_BY_ALIAS)
async def get_event(event_id: str, datastore: EventRepositoryDep, entities: EntityRepositoryDep) -> EventWithLinks:
    """Fetch one event with its participants and places, and whether it is in the graph."""
    event = await datastore.get_event_with_links(event_id)
    if event is None:
        raise EntityNotFoundError("Event", event_id)
    return event.model_copy(update={"is_in_graph": await entities.get_entity(event_id) is not None})


@router.post("/{event_id}/graph", summary="Add an event to the graph", response_model=Entity, **_BY_ALIAS)
async def add_event_to_graph(event_id: str, entities: EntityDatastoreDep) -> Entity:
    """Make the event a graph node: an `event` entity with the event's id.

    Its resolved participants join it by `participant_in`. Adding it again returns the same entity.
    """
    return await entities.add_event(event_id)


@router.delete("/{event_id}/graph", summary="Take an event out of the graph", status_code=204)
async def remove_event_from_graph(
    event_id: str, entities: EntityDatastoreDep, comments: CommentDatastoreDep
) -> Response:
    """Delete the event's entity node, with the comments on it; the event itself is kept."""
    if not await entities.remove_event(event_id):
        raise EntityNotFoundError("Event in the graph", event_id)
    await comments.delete_by_commentable(commentable_type=CommentableType.ENTITY, commentable_id=event_id)
    return Response(status_code=204)


@router.patch("/{event_id}", summary="Update an event", response_model=Event, **_BY_ALIAS)
async def update_event(event_id: str, data: EventUpdate, user: CurrentUserDep, datastore: EventDatastoreDep) -> Event:
    """Patch an event's fields (time, status, details, verification, tags)."""
    event = await datastore.update_event(event_id, data, user_id=user.id)
    if event is None:
        raise EntityNotFoundError("Event", event_id)
    return event


@router.delete("/{event_id}", summary="Delete an event", status_code=204)
async def delete_event(event_id: str, user: CurrentUserDep, datastore: EventDatastoreDep) -> Response:
    """Delete an event and its participant/place rows."""
    if not await datastore.delete_event(event_id, user_id=user.id):
        raise EntityNotFoundError("Event", event_id)
    return Response(status_code=204)


@router.get(
    "/{event_id}/participants",
    summary="List participants",
    response_model=list[EventParticipant],
    **_BY_ALIAS,
)
async def list_participants(event_id: str, datastore: EventRepositoryDep) -> list[EventParticipant]:
    """People and organisations attached to the event."""
    return await datastore.list_participants(event_id)


@router.post(
    "/{event_id}/participants",
    summary="Attach a participant",
    response_model=EventParticipant,
    **_BY_ALIAS,
)
async def add_participant(
    event_id: str, payload: EventParticipantCreate, datastore: EventDatastoreDep
) -> EventParticipant:
    """Attach a person/organisation to the event (resolved entity or bare name)."""
    if await datastore.get_event(event_id) is None:
        raise EntityNotFoundError("Event", event_id)
    return await datastore.add_participant(event_id=event_id, payload=payload)


@router.delete("/participants/{participant_id}", summary="Detach a participant", status_code=204)
async def delete_participant(participant_id: str, datastore: EventDatastoreDep) -> Response:
    """Remove a participant row."""
    if not await datastore.delete_participant(participant_id):
        raise EntityNotFoundError("EventParticipant", participant_id)
    return Response(status_code=204)


@router.get("/{event_id}/places", summary="List places", response_model=list[EventPlace], **_BY_ALIAS)
async def list_places(event_id: str, datastore: EventRepositoryDep) -> list[EventPlace]:
    """Places attached to the event (venue, origin, destination)."""
    return await datastore.list_places(event_id)


@router.post("/{event_id}/places", summary="Attach a place", response_model=EventPlace, **_BY_ALIAS)
async def add_place(event_id: str, payload: EventPlaceCreate, datastore: EventDatastoreDep) -> EventPlace:
    """Attach a place to the event (resolved location or bare text)."""
    if await datastore.get_event(event_id) is None:
        raise EntityNotFoundError("Event", event_id)
    return await datastore.add_place(event_id=event_id, payload=payload)


@router.delete("/places/{place_id}", summary="Detach a place", status_code=204)
async def delete_place(place_id: str, datastore: EventDatastoreDep) -> Response:
    """Remove a place row."""
    if not await datastore.delete_place(place_id):
        raise EntityNotFoundError("EventPlace", place_id)
    return Response(status_code=204)
