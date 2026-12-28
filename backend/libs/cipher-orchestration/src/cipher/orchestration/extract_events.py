"""Calendar-event extraction workflows (EVENT_EXTRACTION enrichment).

Two producers, both writing `event` rows plus *unresolved* `event_participant`
(`raw_name` / `raw_email`) and `event_place` (`raw_text`) links that
`resolve-event-links` later resolves:

* **`.ics` (deterministic)** -- `extract_events_workflow`. Parses a dataset's
  `text/calendar` files (`pyparse.parsers.calendar.ics`); one `VEVENT` -> one
  event (`extractor = "ics"`), carrying the iCalendar fields losslessly (`uid`,
  `recurrence_rule`, `categories`, `sequence`, `url`, `sensitivity`, source
  timestamps; `GEO` -> a geocoded `event_place`). No model.
* **free text (LLM)** -- `extract_text_events_workflow`. Runs `pyprompt` over a
  dataset's email (and, with `--docs`, document) bodies anchored to the file's
  authored date; each event it finds -> one row (`extractor = "llm"`,
  `extraction_model` set), with typed `details` / `url` / `confidence`, deduped
  against existing rows on `uid` then `(title, start date)` /
  `(type, start date, place)`. Opt-in (`cipher extract-events --llm`).

The LLM is too slow to read every file, so a **gate** runs first
(`gate_text_events_workflow`): a zero-shot classifier scores each text for "a
person is taking part in something", the score lands on the file as
`tag_scores["event"]`, and files under the threshold are SKIPPED -- except a small deterministic sample
that still goes to the LLM, so what the gate misses can be measured
(`get_event_gate_report`). Every file the LLM reads is then tagged on `file`:
`event` in `tags` when it found one, in `negative_tags` when it did not --
labels for training a faster first pass later.

Re-runnable: a file with a completed EVENT_EXTRACTION row is skipped until
`reset-events` clears it (which drops both `ics` and `llm` rows, keeping manual,
verified and added-to-graph events).

Extracted events are **not graph nodes**. Most are orders, deliveries and
bookings; an analyst adds the ones worth following (**Add to graph**,
`POST /events/{id}/graph`), which makes an `event` entity with the event's id
joined to its resolved participants by `participant_in`. Nothing here creates
one (docs/entities.md §5).
"""

import asyncio
import hashlib
import re
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from loguru import logger
from pyselectors import resolve_cell
from sqlalchemy import Float, func, select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresEventRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
    PostgresLocationRepository,
)
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.event import EventTable
from cipher.datastores.postgres.tables.event_place import EventPlaceTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.memberships import persist_memberships
from cipher.orchestration.run_recorder import RunStoppedError, stop_if_llm_unreachable
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.email import EmailCategory, EmailMetadata, MessageState, NamedParticipant
from cipher.schemas.graph.event import (
    EVENT_FILE_TAG,
    TRAVEL_FILE_TAG,
    DatePrecision,
    EventCreate,
    EventSensitivity,
    EventStatus,
    EventSuggestion,
    EventType,
)
from cipher.schemas.graph.event_participant import EventParticipantCreate, EventParticipantRole, RsvpStatus
from cipher.schemas.graph.event_place import EventPlaceCreate, EventPlaceRole
from cipher.schemas.graph.location import LocationCreate
from cipher.schemas.graph.ontology import LocationSource, SelectorType
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType, ProcessingStatus
from cipher.schemas.interaction.llm import DEFAULT_LLM_CONCURRENCY, LlmUnreachableError
from cipher.schemas.interaction.tag import TagSource
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from pyparse.parsers.calendar.ics import ParsedCalendarEvent, ParsedCalendarPerson
    from pyprompt import PromptRunner
    from pyprompt.schemas import ParsedEvent
    from sqlalchemy.ext.asyncio import AsyncSession

_EXTRACTOR = "ics"
_LLM_EXTRACTOR = "llm"
_EMAIL_FILETYPE_GROUP = "email"
_DOCUMENT_FILETYPE_GROUP = "document"
_CALENDAR_MIME = "text/calendar"
_CALENDAR_FILETYPE = "ics"

# The filetype groups the LLM event pass scans, in order.
TEXT_EVENT_GROUPS_EMAIL: tuple[str, ...] = (_EMAIL_FILETYPE_GROUP,)
TEXT_EVENT_GROUPS_ALL: tuple[str, ...] = (_EMAIL_FILETYPE_GROUP, _DOCUMENT_FILETYPE_GROUP)

_STATUS_MAP = {
    "CONFIRMED": EventStatus.CONFIRMED,
    "TENTATIVE": EventStatus.TENTATIVE,
    "CANCELLED": EventStatus.CANCELLED,
}

_SENSITIVITY_MAP = {
    "PUBLIC": EventSensitivity.PUBLIC,
    "PRIVATE": EventSensitivity.PRIVATE,
    "CONFIDENTIAL": EventSensitivity.CONFIDENTIAL,
}

_PARTSTAT_MAP = {
    "NEEDS-ACTION": RsvpStatus.NEEDS_ACTION,
    "ACCEPTED": RsvpStatus.ACCEPTED,
    "DECLINED": RsvpStatus.DECLINED,
    "TENTATIVE": RsvpStatus.TENTATIVE,
    "DELEGATED": RsvpStatus.DELEGATED,
}

_RESOURCE_CUTYPES = {"ROOM", "RESOURCE"}

_TYPE_KEYWORDS: tuple[tuple[EventType, tuple[str, ...]], ...] = (
    (EventType.TRAVEL, ("flight", "train", "airline", "rail", "boarding", "rental car", "car rental")),
    (EventType.LODGING, ("hotel", "lodging", "check-in", "check in", "checkin", "airbnb", "stay")),
    (EventType.RESERVATION, ("reservation", "dinner", "lunch", "table", "booking")),
    (EventType.DELIVERY, ("delivery", "shipment", "package", "arriving")),
    (EventType.GATHERING, ("conference", "summit", "wedding", "party", "ceremony", "festival", "reunion")),
    (EventType.MEETING, ("meeting", "call", "sync", "1:1", "standup", "interview")),
)


def _infer_type(parsed: "ParsedCalendarEvent") -> EventType:
    """Best-effort event type from CATEGORIES + SUMMARY keywords."""
    haystack = " ".join([*parsed.categories, parsed.summary or ""]).lower()
    for event_type, needles in _TYPE_KEYWORDS:
        if any(needle in haystack for needle in needles):
            return event_type
    return EventType.OTHER


def _aware(value: datetime | None) -> datetime | None:
    """Coerce a naive datetime to UTC so it stores in a timestamptz column."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _to_event_create(parsed: "ParsedCalendarEvent", *, dataset_id: str, file_id: str) -> EventCreate | None:
    """Map one parsed VEVENT to an `EventCreate`; None when it has no start."""
    date_start = _aware(parsed.date_start)
    if date_start is None:
        return None
    return EventCreate(
        dataset_ids=[dataset_id],
        file_id=file_id,
        event_type=_infer_type(parsed),
        title=(parsed.summary or "Untitled event")[:512],
        summary=parsed.description,
        date_start=date_start,
        date_end=_aware(parsed.date_end),
        timezone=parsed.timezone,
        is_all_day=parsed.is_all_day,
        date_precision=DatePrecision.DAY if parsed.is_all_day else DatePrecision.EXACT,
        status=_STATUS_MAP.get(parsed.status or "", EventStatus.CONFIRMED),
        categories=parsed.categories,
        sensitivity=_SENSITIVITY_MAP.get(parsed.event_class or ""),
        uid=parsed.uid,
        recurrence_rule=parsed.recurrence_rule,
        sequence=parsed.sequence,
        source_created=_aware(parsed.date_source_created or parsed.date_stamp),
        source_last_modified=_aware(parsed.date_source_modified),
        extractor=_EXTRACTOR,
    )


_NAME_WITH_ADDRESS = re.compile(r"^(?P<name>.*?)\s*<(?P<address>[^<>\s]+@[^<>\s]+)>$")


def _participant_identity(name: str | None, email: str | None) -> tuple[str | None, str | None]:
    """(raw_name, raw_email): the address normalized as a selector.

    An address given as the name moves to email: bare, or `Name <address>` as the prompt's author / recipient line
    writes it.
    """
    name = (name or "").strip() or None
    if not email and name and (written := _NAME_WITH_ADDRESS.match(name)):
        name, email = written["name"].strip(" \"'") or None, written["address"]
    if not email and name and (span := resolve_cell(name, SelectorType.EMAIL)):
        return None, span.normalized_value
    if email and (span := resolve_cell(email, SelectorType.EMAIL)):
        email = span.normalized_value
    return name, (email or "").strip().lower() or None


# What a model writes when the passage names nobody: the author's or the reader's words for themselves.
_AUTHOR_STAND_INS = frozenset({"sender", "author", "writer", "i", "me", "we", "us", "myself", "self"})
_RECIPIENT_STAND_INS = frozenset({"recipient", "you", "your", "yourself", "reader"})
_NOBODY_STAND_INS = frozenset({"unknown", "someone", "user", "n/a", "none"})


def _llm_participant_identity(
    name: str, *, author: NamedParticipant | None, recipient: NamedParticipant | None = None
) -> tuple[str | None, str | None]:
    """(raw_name, raw_email) for a model-read participant.

    A stand-in for the author becomes the email's From, one for the reader its one To recipient; else dropped.
    """
    key = name.strip().strip(".\"'").lower()
    stand_in_for = author if key in _AUTHOR_STAND_INS else recipient if key in _RECIPIENT_STAND_INS else None
    if stand_in_for is not None:
        return _participant_identity(stand_in_for.name, stand_in_for.value)
    if key in _NOBODY_STAND_INS | _AUTHOR_STAND_INS | _RECIPIENT_STAND_INS:
        return None, None
    return _participant_identity(name, None)


def _cal_participant(person: "ParsedCalendarPerson", role: EventParticipantRole) -> EventParticipantCreate | None:
    """Map an `.ics` ORGANIZER/ATTENDEE to an unresolved `EventParticipantCreate`."""
    name, email = _participant_identity(person.name, person.email)
    if not name and not email:
        return None
    return EventParticipantCreate(
        raw_name=name,
        raw_email=email,
        role=role,
        rsvp_status=_PARTSTAT_MAP.get(person.partstat or ""),
        is_resource=(person.cutype or "") in _RESOURCE_CUTYPES,
    )


async def _extract_calendar_file(
    file_resource: dict,
    event_repo: PostgresEventRepository,
    location_repo: PostgresLocationRepository,
) -> int:
    """Parse one `.ics` file into event rows (+ unresolved participant/place links); caller commits."""
    from pyparse.parsers.calendar.ics import parse_events

    file_id = file_resource["id"]
    dataset_id = file_resource["dataset_id"]

    payload = read_bytes(file_resource["uri"])
    written = 0
    for parsed in parse_events(payload):
        create = _to_event_create(parsed, dataset_id=dataset_id, file_id=file_id)
        if create is None:
            continue
        event = await event_repo.add_event(create)

        people = [(parsed.organizer, EventParticipantRole.ORGANIZER)] if parsed.organizer else []
        people += [(person, EventParticipantRole.ATTENDEE) for person in parsed.attendees]
        for person, role in people:
            payload = _cal_participant(person, role)
            if payload is not None:
                await event_repo.add_participant(event_id=event.id, payload=payload)

        await _attach_calendar_place(
            parsed,
            event_id=event.id,
            dataset_id=dataset_id,
            file_id=file_id,
            event_repo=event_repo,
            location_repo=location_repo,
        )
        written += 1
    return written


async def _attach_calendar_place(
    parsed: "ParsedCalendarEvent",
    *,
    event_id: str,
    dataset_id: str,
    file_id: str,
    event_repo: PostgresEventRepository,
    location_repo: PostgresLocationRepository,
) -> None:
    """Attach the VEVENT's place: a geocoded `location` when `GEO` is present, else raw `LOCATION` text."""
    venue = (parsed.location or "").strip() or None
    if parsed.geo is not None:
        latitude, longitude = parsed.geo
        location = await location_repo.add_location(
            LocationCreate(
                dataset_ids=[dataset_id],
                file_id=file_id,
                latitude=latitude,
                longitude=longitude,
                name=venue,
                source=LocationSource.NAME_MENTION,
            )
        )
        await event_repo.add_place(
            event_id=event_id,
            payload=EventPlaceCreate(location_id=location.id, raw_text=venue, role=EventPlaceRole.VENUE),
        )
    elif venue:
        await event_repo.add_place(event_id=event_id, payload=EventPlaceCreate(raw_text=venue))


async def queue_event_extraction_enrichments(session: "AsyncSession", dataset_id: str) -> int:
    """Queue EVENT_EXTRACTION enrichments for a dataset's calendar files (mime `text/calendar`)."""
    stmt = (
        select(FileTable)
        .outerjoin(
            EnrichmentTable,
            (EnrichmentTable.enrichable_id == FileTable.id)
            & (EnrichmentTable.enrichable_type == EnrichableType.FILE)
            & (EnrichmentTable.enrichment_type == EnrichmentType.EVENT_EXTRACTION),
        )
        .where(
            EnrichmentTable.id.is_(None),
            FileTable.dataset_id == dataset_id,
            FileTable.mime_type == _CALENDAR_MIME,
        )
    )
    files = (await session.execute(stmt)).scalars().all()
    for file in files:
        session.add(
            EnrichmentTable(
                enrichable_type=EnrichableType.FILE,
                enrichable_id=file.id,
                enrichment_type=EnrichmentType.EVENT_EXTRACTION,
                status=ProcessingStatus.PENDING,
            )
        )
    await session.commit()
    return len(files)


async def extract_events_workflow(
    session: "AsyncSession",
    dataset_id: str,
    batch_size: int = 50,
) -> int:
    """Parse a dataset's `.ics` files into events. Returns files processed.

    Only claims calendar files' rows: email / document rows of the same enrichment type
    belong to the LLM pass and stay pending for it.
    """
    calendar_files = await queue_event_extraction_enrichments(session=session, dataset_id=dataset_id)

    enrichment_repo = PostgresEnrichmentRepository(session=session)
    event_repo = PostgresEventRepository(session=session)
    location_repo = PostgresLocationRepository(session=session)

    total = calendar_files
    count = failed_count = event_count = 0

    with tqdm(total=total, desc="Extracting events", unit=" file") as pbar:
        while True:
            batch = await enrichment_repo.get_pending_batch(
                enrichment_type=EnrichmentType.EVENT_EXTRACTION,
                enrichable_type=EnrichableType.FILE,
                batch_size=batch_size,
                dataset_id=dataset_id,
                filetype_filter=_CALENDAR_FILETYPE,
            )
            if not batch:
                break

            await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()

            completed, failed = [], {}
            for item in batch:
                try:
                    event_count += await _extract_calendar_file(
                        file_resource=item.resource, event_repo=event_repo, location_repo=location_repo
                    )
                    await session.commit()
                    completed.append(item.enrichment.id)
                except Exception as e:
                    logger.error(f"Calendar extraction failed for file {item.resource['id']}: {e}")
                    await session.rollback()
                    failed[item.enrichment.id] = e

            if completed:
                await enrichment_repo.mark_completed_batch(completed)
            await enrichment_repo.mark_failed(failed)
            await session.commit()

            count += len(completed)
            failed_count += len(failed)
            pbar.set_postfix(failed=failed_count, events=event_count)
            pbar.update(len(completed) + len(failed))

    logger.success(f"Extracted {event_count} events from {count} calendar files ({failed_count} failed)")
    return count


async def get_event_extraction_stats(session: "AsyncSession", dataset_id: str | None = None) -> dict:
    """Enrichment stats for event extraction."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    return await enrichment_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.EVENT_EXTRACTION,
    )


# --------------------------------------------------------------------------- #
# LLM path: free-text event extraction over email / document bodies           #
# --------------------------------------------------------------------------- #
_PARTICIPANT_ROLES = {r.value for r in EventParticipantRole}
_PLACE_ROLES = {r.value for r in EventPlaceRole}


def _parse_iso(value: str | None, *, tz: str | None = None) -> datetime | None:
    """Best-effort ISO 8601 -> aware datetime (date-only allowed); None on failure.

    A naive result is localized to `tz` (an IANA name) when given, else to UTC.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(value.strip()[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        return parsed
    if tz:
        try:
            return parsed.replace(tzinfo=ZoneInfo(tz))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return parsed.replace(tzinfo=UTC)


def _place_text(place) -> str:
    """Surface text of a place, whether it is an LLM `LlmEventPlace` or an `event_place` row."""
    return (getattr(place, "text", None) or getattr(place, "raw_text", None) or "").strip()


def _primary_place(places) -> str | None:
    """The place text to key dedup on: a `destination` if there is one, else the first non-empty."""
    ordered = sorted(places or [], key=lambda p: str(getattr(p, "role", "")).lower() != "destination")
    for place in ordered:
        text = _place_text(place)
        if text:
            return text
    return None


def _dedup_keys(
    *, title: str, date_start: datetime, event_type: EventType | str, place: str | None, uid: str | None
) -> set[str]:
    """The set of keys an event matches on. Two events collide if any key is shared."""
    day = date_start.date().isoformat()
    keys = {
        f"td:{normalize_name(title)}|{day}",
        f"tp:{event_type}|{day}|{normalize_name(place or title)}",
    }
    if uid:
        keys.add(f"uid:{uid.strip()}")
    return keys


def _llm_event_to_create(
    parsed: "ParsedEvent", *, dataset_id: str, file_id: str, model: str | None
) -> EventCreate | None:
    """Map one LLM `ParsedEvent` to an `EventCreate`; None when it has no usable start."""
    date_start = _parse_iso(parsed.date_start, tz=parsed.timezone)
    if date_start is None:
        return None
    return EventCreate(
        dataset_ids=[dataset_id],
        file_id=file_id,
        event_type=parsed.event_type,
        title=(parsed.title or "Untitled event")[:512],
        summary=parsed.summary,
        date_start=date_start,
        date_end=_parse_iso(parsed.date_end, tz=parsed.timezone),
        timezone=parsed.timezone,
        is_all_day=parsed.is_all_day,
        date_precision=parsed.date_precision,
        status=parsed.status,
        details=parsed.details,
        confidence=parsed.confidence,
        extractor=_LLM_EXTRACTOR,
        extraction_model=model,
    )


def llm_event_links(
    parsed: "ParsedEvent", *, author: NamedParticipant | None, recipient: NamedParticipant | None = None
) -> tuple[list[EventParticipantCreate], list[EventPlaceCreate]]:
    """The participants and places of one LLM `ParsedEvent`, stand-ins resolved to `author` / `recipient` or dropped."""
    participants: list[EventParticipantCreate] = []
    for participant in parsed.participants:
        name, email = _llm_participant_identity(participant.name, author=author, recipient=recipient)
        if not name and not email:
            continue
        role = participant.role.strip().lower()
        participants.append(
            EventParticipantCreate(
                raw_name=name,
                raw_email=email,
                role=role if role in _PARTICIPANT_ROLES else EventParticipantRole.ATTENDEE,
            )
        )
    places = [
        EventPlaceCreate(
            raw_text=place.text.strip(),
            role=role if (role := place.role.strip().lower()) in _PLACE_ROLES else EventPlaceRole.VENUE,
        )
        for place in parsed.places
        if place.text.strip()
    ]
    return participants, places


async def persist_llm_events(
    events: "list[ParsedEvent]",
    *,
    dataset_id: str,
    file_id: str,
    model: str | None,
    seen: set[str],
    event_repo: PostgresEventRepository,
    author: NamedParticipant | None = None,
    recipient: NamedParticipant | None = None,
) -> int:
    """Write one file's LLM `ParsedEvent`s as `event` (+ participant/place) rows.

    Skips an event whose dedup keys are already in `seen` (mutated in place).
    `author` (the email's From) stands in for "Sender" / "me", `recipient` (its one To) for "you";
    other stand-in names are dropped.
    Returns events written; caller commits. Shared by `extract_text_events_workflow` and the
    combined `extract_llm_workflow`.
    """
    written = 0
    for parsed in events:
        create = _llm_event_to_create(parsed, dataset_id=dataset_id, file_id=file_id, model=model)
        if create is None:
            continue
        keys = _dedup_keys(
            title=create.title,
            date_start=create.date_start,
            event_type=create.event_type,
            place=_primary_place(parsed.places),
            uid=None,
        )
        if keys & seen:
            continue
        seen |= keys

        event = await event_repo.add_event(create)
        participants, places = llm_event_links(parsed, author=author, recipient=recipient)
        for participant in participants:
            await event_repo.add_participant(event_id=event.id, payload=participant)
        for place in places:
            await event_repo.add_place(event_id=event.id, payload=place)
        written += 1
    return written


async def suggest_file_events(
    session: "AsyncSession", runner: "PromptRunner", file_id: str, *, dataset_id: str, travel_only: bool = False
) -> list[EventSuggestion]:
    """Read one file's text with the events prompt and return what it finds, without storing anything.

    Returns:
        The events found, each with its participants and places; empty when the file has no text.
    """
    extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    if extracted is None or not (extracted.content or "").strip():
        return []
    author, recipient = _author(extracted), _recipient(extracted)
    await session.commit()  # hold no transaction while the model works
    result = await runner.extract_events(
        extracted.content,
        reference_date=_reference_date(extracted),
        author=_author_label(author),
        recipient=_author_label(recipient),
        travel_only=travel_only,
    )
    from pyprompt.prompts.registry import EVENTS, TRAVEL_EVENTS

    model = runner.pack_model_name(TRAVEL_EVENTS if travel_only else EVENTS)
    suggestions: list[EventSuggestion] = []
    for parsed in result.events:
        create = _llm_event_to_create(parsed, dataset_id=dataset_id, file_id=file_id, model=model)
        if create is None:
            continue
        participants, places = llm_event_links(parsed, author=author, recipient=recipient)
        suggestions.append(
            EventSuggestion(**create.model_dump(by_alias=False), participants=participants, places=places)
        )
    return suggestions


# --------------------------------------------------------------------------- #
# Gate: a cheap first pass deciding which files the LLM reads                 #
# --------------------------------------------------------------------------- #
EVENT_GATE_LABELS: dict[str, str] = {
    "personal_event": "booking confirmation, itinerary, reservation, or arranging to meet",
    "membership": "club, gym, team, association, or school membership welcome, renewal, or dues receipt",
    "marketing": "marketing, promotion, or newsletter",
}
# Travel-only pass (`--travel-only`): the one label it scores, and the cutoff measured on a random 602 Enron emails
# (0.4 let 7.8% through, 0.5 5.5%, against 73% for the event labels).
TRAVEL_GATE_LABELS: dict[str, str] = {
    TRAVEL_FILE_TAG: "flight, train, car rental or hotel booking, travel itinerary, or travel arrangements"
}
DEFAULT_TRAVEL_GATE_THRESHOLD = 0.5
# The LLM pass also reads memberships, so either label lets an email through.
_GATE_POSITIVE_LABELS = ("personal_event", "membership")
_GATE_MARKETING_LABEL = "marketing"
# Recall first: junk is cheap to mark invalid in bulk, a missed event is never seen.
DEFAULT_GATE_THRESHOLD = 0.4
DEFAULT_GATE_SAMPLE_RATE = 0.05
# The mail client's own classifier: its promotions tab and spam folder held none of the events the LLM
# found on a real mailbox, yet a third of what the GLiNER score passes. Skipped emails are still scored
# (and sampled), so what this costs stays measurable.
DEFAULT_GATE_SKIP_CATEGORIES = frozenset({EmailCategory.PROMOTIONS})
DEFAULT_GATE_SKIP_STATES = frozenset({MessageState.SPAM})
_GATE_MAX_CHARS = 20_000


def event_gate_score(label_scores: dict[str, float]) -> float:
    """Collapse the gate labels' scores into one "someone takes part in or belongs to something" score."""
    return max(label_scores.get(label, 0.0) for label in _GATE_POSITIVE_LABELS)


def gate_scorer(
    classify: Callable[[list[str], dict[str, str]], list[dict[str, float]]], *, travel_only: bool
) -> Callable[[list[str]], list[float]]:
    """`score_texts` for `gate_text_events_workflow` from a GLiNER `classify`: the event labels, or travel alone."""
    if travel_only:
        return lambda texts: [scores[TRAVEL_FILE_TAG] for scores in classify(texts, TRAVEL_GATE_LABELS)]
    return lambda texts: [event_gate_score(scores) for scores in classify(texts, EVENT_GATE_LABELS)]


def gate_skip_reason(
    score: float,
    metadata: dict | None,
    *,
    threshold: float,
    skip_categories: frozenset[EmailCategory] = DEFAULT_GATE_SKIP_CATEGORIES,
    skip_states: frozenset[MessageState] = DEFAULT_GATE_SKIP_STATES,
) -> str | None:
    """Why the gate keeps a text from the LLM (stored on the skipped row), or None when it passes.

    The mail client's verdict (state, then category) is reported ahead of a low score.
    """
    if metadata and "email_client" in metadata:
        email = EmailMetadata.model_validate(metadata)
        if states := [state for state in email.message_states() if state in skip_states]:
            return f"mail state: {states[0]}"
        if skipped := sorted(skip_categories.intersection(email.client_categories())):
            return f"mail category: {skipped[0]}"
    if score < threshold:
        return f"gate score below {threshold:.2f}"
    return None


def _in_gate_sample(file_id: str, sample_rate: float) -> bool:
    """Whether a gate-rejected file is still read by the LLM (a stable slice, so re-runs agree)."""
    return int(hashlib.sha256(file_id.encode()).hexdigest()[:8], 16) < sample_rate * 0x1_0000_0000


async def gate_text_events_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    score_texts: Callable[[list[str]], list[float]],
    threshold: float = DEFAULT_GATE_THRESHOLD,
    sample_rate: float = DEFAULT_GATE_SAMPLE_RATE,
    filetype_groups: tuple[str, ...] = TEXT_EVENT_GROUPS_EMAIL,
    skip_categories: frozenset[EmailCategory] = DEFAULT_GATE_SKIP_CATEGORIES,
    skip_states: frozenset[MessageState] = DEFAULT_GATE_SKIP_STATES,
    batch_size: int = 64,
    model: str,
    tag: str = EVENT_FILE_TAG,
) -> int:
    """Score every pending, ungated text file and skip the ones unlikely to hold an event.

    Returns files skipped. `score_texts` maps texts to scores (0-1), stored as the
    file content's score for `tag` (`event`, or `travel` for a travel-only pass) and attributed to `model`. Files scoring under
    `threshold`, or emails the mail client filed under `skip_categories` / `skip_states`,
    are marked SKIPPED unless they fall in the `sample_rate` slice kept for measuring the
    gate. Pending files already scored (a copy of scored content, or a re-run with new
    settings) are re-decided from their stored score instead of being re-read.
    """
    rule = partial(gate_skip_reason, threshold=threshold, skip_categories=skip_categories, skip_states=skip_states)
    await queue_text_event_extraction_enrichments(
        session=session, dataset_id=dataset_id, filetype_groups=filetype_groups
    )
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    file_repo = PostgresFileRepository(session=session)
    pending = (
        select(
            EnrichmentTable.id,
            FileTable.id,
            func.left(ExtractedTextTable.content, _GATE_MAX_CHARS),
            FileTable.metadata_,
        )
        .join(FileTable, EnrichmentTable.enrichable_id == FileTable.id)
        .join(ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id)
        .where(
            EnrichmentTable.enrichable_type == EnrichableType.FILE,
            EnrichmentTable.enrichment_type == EnrichmentType.EVENT_EXTRACTION,
            EnrichmentTable.status == ProcessingStatus.PENDING,
            ~FileTable.tag_scores.has_key(tag),
            FileTable.dataset_id == dataset_id,
            FileTable.filetype_group.in_(filetype_groups),
            FileTable.mime_type != _CALENDAR_MIME,
        )
    )
    already_scored = (
        await session.execute(
            select(
                EnrichmentTable.id,
                FileTable.id,
                FileTable.tag_scores[tag].astext.cast(Float),
                FileTable.metadata_,
            )
            .join(FileTable, EnrichmentTable.enrichable_id == FileTable.id)
            .where(
                EnrichmentTable.enrichable_type == EnrichableType.FILE,
                EnrichmentTable.enrichment_type == EnrichmentType.EVENT_EXTRACTION,
                EnrichmentTable.status == ProcessingStatus.PENDING,
                FileTable.tag_scores.has_key(tag),
                FileTable.dataset_id == dataset_id,
            )
        )
    ).all()
    copies = {
        e: reason
        for e, file_id, score, metadata in already_scored
        if (reason := rule(score, metadata)) and not _in_gate_sample(file_id, sample_rate)
    }
    await enrichment_repo.mark_skipped(copies)
    redecided = len(copies)
    skipped = 0

    total = (await session.execute(select(func.count()).select_from(pending.subquery()))).scalar_one()
    gated = 0

    with tqdm(total=total, desc="Gating events", unit=" file") as pbar:
        while rows := (await session.execute(pending.limit(batch_size))).all():
            scores = await asyncio.to_thread(score_texts, [content for _, _, content, _ in rows])
            await file_repo.set_tag_scores(
                tag=tag,
                scores={file_id: score for (_, file_id, _, _), score in zip(rows, scores, strict=True)},
                model=model,
            )
            await session.commit()
            rejected = {
                enrichment_id: reason
                for (enrichment_id, file_id, _, metadata), score in zip(rows, scores, strict=True)
                if (reason := rule(score, metadata)) and not _in_gate_sample(file_id, sample_rate)
            }
            await enrichment_repo.mark_skipped(rejected)
            await session.commit()

            gated += len(rows)
            skipped += len(rejected)
            pbar.set_postfix(skipped=skipped)
            pbar.update(len(rows))

    logger.success(
        f"Gated {gated} new text files: {gated - skipped} go to the LLM, {skipped} skipped; "
        f"{redecided} already-scored files skipped under the current gate settings"
    )
    return skipped + redecided


async def tag_event_files(
    session: "AsyncSession", *, with_events: list[str], without_events: list[str], model: str, tag: str = EVENT_FILE_TAG
) -> None:
    """Label files the LLM read: `tag` positive when it found an event, negative when it did not (as `model`)."""
    file_repo = PostgresFileRepository(session=session)
    for file_ids, label in ((with_events, ModelTagType.POSITIVE), (without_events, ModelTagType.NEGATIVE)):
        await file_repo.tag_files(file_ids=file_ids, tag=tag, label=label, source=TagSource.model(model))
        await session.commit()


async def get_event_gate_report(
    session: "AsyncSession",
    dataset_id: str,
    *,
    threshold: float,
    skip_categories: frozenset[EmailCategory] = DEFAULT_GATE_SKIP_CATEGORIES,
    skip_states: frozenset[MessageState] = DEFAULT_GATE_SKIP_STATES,
    tag: str = EVENT_FILE_TAG,
) -> dict:
    """How the gate did against the LLM: pass rate, and recall estimated from the sampled rejects (`tag`'s scores)."""
    rows = (
        await session.execute(
            select(
                FileTable.tag_scores[tag].astext.cast(Float),
                EnrichmentTable.status,
                FileTable.tags.has_key(tag),
                FileTable.metadata_,
            )
            .join(FileTable, EnrichmentTable.enrichable_id == FileTable.id)
            .where(
                EnrichmentTable.enrichment_type == EnrichmentType.EVENT_EXTRACTION,
                EnrichmentTable.enrichable_type == EnrichableType.FILE,
                FileTable.tag_scores.has_key(tag),
                FileTable.dataset_id == dataset_id,
            )
        )
    ).all()
    report: dict[str, Any] = dict.fromkeys(
        ("gated", "passed", "skipped", "passed_read", "passed_with_events", "rejected_read", "rejected_with_events"), 0
    )
    for score, status, has_event, metadata in rows:
        passed = not gate_skip_reason(
            score, metadata, threshold=threshold, skip_categories=skip_categories, skip_states=skip_states
        )
        read = status == ProcessingStatus.COMPLETED
        side = "passed" if passed else "rejected"
        report["gated"] += 1
        report["passed"] += passed
        report["skipped"] += status == ProcessingStatus.SKIPPED
        report[f"{side}_read"] += read
        report[f"{side}_with_events"] += bool(has_event)
    report |= {
        "tag": tag,
        "threshold": threshold,
        "skip_categories": sorted(skip_categories),
        "skip_states": sorted(skip_states),
    }
    rejected = report["gated"] - report["passed"]
    if report["rejected_read"] and report["passed_read"]:
        missed = report["rejected_with_events"] / report["rejected_read"] * rejected
        found = report["passed_with_events"] / report["passed_read"] * report["passed"]
        report["estimated_recall"] = round(found / (found + missed), 3) if found + missed else None
    return report


def _reference_date(extracted) -> str | None:
    """ISO date the source was authored, to anchor relative dates in the LLM pass."""
    metadata = getattr(extracted, "metadata", None)
    if metadata is None:
        return None
    authored = getattr(metadata, "date_sent", None) or getattr(metadata, "date_content_created", None)
    return authored.date().isoformat() if authored is not None else None


def _author(extracted) -> NamedParticipant | None:
    """The email's From, so the LLM pass can name "I" / "we" (None for non-email text)."""
    metadata = getattr(extracted, "metadata", None)
    return getattr(metadata, "sent_from", None) if metadata is not None else None


def _recipient(extracted) -> NamedParticipant | None:
    """The email's one To recipient, so the LLM pass can name "you" (None with several To, or for non-email text)."""
    sent_to = getattr(getattr(extracted, "metadata", None), "sent_to", None) or []
    return sent_to[0] if len(sent_to) == 1 else None


def _author_label(author: NamedParticipant | None) -> str | None:
    if author is None:
        return None
    return " ".join(part for part in (author.name, f"<{author.value}>" if author.value else None) if part) or None


async def _load_event_dedup_keys(session: "AsyncSession", dataset_id: str) -> set[str]:
    """Every dedup key for the dataset's existing events, so the LLM pass never re-adds one."""
    rows = (
        await session.execute(
            select(EventTable.id, EventTable.title, EventTable.date_start, EventTable.event_type, EventTable.uid).where(
                EventTable.dataset_ids.contains([dataset_id])
            )
        )
    ).all()
    if not rows:
        return set()

    place_rows = (
        await session.execute(
            select(EventPlaceTable.event_id, EventPlaceTable.raw_text, EventPlaceTable.role).where(
                EventPlaceTable.event_id.in_([r.id for r in rows])
            )
        )
    ).all()
    places_by_event: dict[str, list] = {}
    for place in place_rows:
        places_by_event.setdefault(place.event_id, []).append(place)

    keys: set[str] = set()
    for row in rows:
        keys |= _dedup_keys(
            title=row.title,
            date_start=row.date_start,
            event_type=row.event_type,
            place=_primary_place(places_by_event.get(row.id, [])),
            uid=row.uid,
        )
    return keys


async def queue_text_event_extraction_enrichments(
    session: "AsyncSession", dataset_id: str, *, filetype_groups: "tuple[str, ...]" = TEXT_EVENT_GROUPS_EMAIL
) -> int:
    """Queue EVENT_EXTRACTION enrichments for a dataset's files in the given filetype groups."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        count += await enrichment_repo.queue_enrichments_by_filter(
            dataset_id=dataset_id,
            enrichment_type=EnrichmentType.EVENT_EXTRACTION,
            filetype_group=group,
        )
    await session.commit()
    return count


async def extract_text_events_workflow(
    session: "AsyncSession",
    dataset_id: str,
    batch_size: int | None = None,
    model: str | None = None,
    filetype_groups: tuple[str, ...] = TEXT_EVENT_GROUPS_EMAIL,
    concurrency: int = DEFAULT_LLM_CONCURRENCY,
    travel_only: bool = False,
) -> int:
    """Run `pyprompt` over a dataset's email (and optionally document) bodies into `event` rows.

    With `travel_only` the LLM looks for trips and stays only (no memberships), and files read are tagged
    `travel` instead of `event`: finding no trip says nothing about other events.

    Returns files processed. Each file's text is anchored to its authored date so
    relative dates ("next Friday") resolve; events are deduped against every
    existing row in the dataset (`.ics` included). `concurrency` LLM calls are in
    flight at once so the server can batch them; writes stay serial. Each file
    read is tagged `event` positive or negative (see `tag_event_files`). Files are claimed
    `batch_size` at a time (default four per LLM call in flight, so one slow file holds back little).
    """
    batch_size = batch_size or concurrency * 4
    from pyprompt import PromptRunner, Settings

    await queue_text_event_extraction_enrichments(
        session=session, dataset_id=dataset_id, filetype_groups=filetype_groups
    )

    settings = Settings()
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    event_repo = PostgresEventRepository(session=session)
    runner = PromptRunner(settings)
    resolved_model = model or settings.llm.model
    seen = await _load_event_dedup_keys(session, dataset_id)
    semaphore = asyncio.Semaphore(concurrency)

    async def _call(item, extracted):
        async with semaphore:
            try:
                return item, await runner.extract_events(
                    extracted.content,
                    reference_date=_reference_date(extracted),
                    author=_author_label(_author(extracted)),
                    recipient=_author_label(_recipient(extracted)),
                    travel_only=travel_only,
                )
            except LlmUnreachableError:
                raise
            except Exception as e:  # noqa: BLE001 -- reported per file below
                return item, e

    total = 0
    for group in filetype_groups:
        total += await enrichment_repo.count_pending(
            enrichment_type=EnrichmentType.EVENT_EXTRACTION,
            enrichable_type=EnrichableType.FILE,
            dataset_id=dataset_id,
            filetype_group_filter=group,
        )
    count = failed_count = event_count = 0
    attempted: set[str] = set()

    with tqdm(total=total, desc="Extracting events (llm)", unit=" file") as pbar:
        for group in filetype_groups:
            while True:
                batch = await enrichment_repo.get_pending_batch(
                    enrichment_type=EnrichmentType.EVENT_EXTRACTION,
                    enrichable_type=EnrichableType.FILE,
                    batch_size=batch_size,
                    dataset_id=dataset_id,
                    filetype_group_filter=group,
                )
                batch = [item for item in batch if item.enrichment.id not in attempted]
                if not batch:
                    break
                attempted.update(item.enrichment.id for item in batch)

                await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
                await session.commit()

                completed, failed, work = [], {}, []
                for item in batch:
                    extracted = (
                        await extracted_text_repo.get_by_file_id(item.resource["id"])
                        if item.resource.get("mime_type") != _CALENDAR_MIME
                        else None
                    )
                    if extracted is None or not (extracted.content or "").strip():
                        completed.append(item.enrichment.id)
                    else:
                        work.append((item, extracted))

                with_events, without_events = [], []
                extracted_by_file = {item.resource["id"]: extracted for item, extracted in work}
                for item, result in await stop_if_llm_unreachable(
                    asyncio.gather(*(_call(*w) for w in work)),
                    session=session,
                    enrichment_ids=[item.enrichment.id for item in batch],
                ):
                    file_id = item.resource["id"]
                    if isinstance(result, Exception):
                        logger.error(f"LLM event extraction failed for file {file_id}: {result}")
                        failed[item.enrichment.id] = result
                        continue
                    try:
                        event_count += await persist_llm_events(
                            result.events,
                            dataset_id=item.resource["dataset_id"],
                            file_id=file_id,
                            model=resolved_model,
                            seen=seen,
                            event_repo=event_repo,
                            author=_author(extracted_by_file[file_id]),
                            recipient=_recipient(extracted_by_file[file_id]),
                        )
                        await persist_memberships(
                            session,
                            result.memberships,
                            extracted=extracted_by_file[file_id],
                            dataset_id=item.resource["dataset_id"],
                            file_id=file_id,
                        )
                        await session.commit()
                        (with_events if result.events else without_events).append(file_id)
                        completed.append(item.enrichment.id)
                    except Exception as e:
                        logger.error(f"Persisting LLM events failed for file {file_id}: {e}")
                        await session.rollback()
                        failed[item.enrichment.id] = e

                # A whole batch failing is the server, not the files: requeue it untouched and stop.
                if failed and not completed:
                    await enrichment_repo.release_claims(list(failed))
                    await session.commit()
                    raise RunStoppedError(
                        f"Every file in a batch failed ({len(failed)}); stopped after {count} files and put the "
                        f"batch back in the queue. Check the LLM server and the last error above, then re-run."
                    )

                await tag_event_files(
                    session,
                    with_events=with_events,
                    without_events=without_events,
                    model=resolved_model,
                    tag=TRAVEL_FILE_TAG if travel_only else EVENT_FILE_TAG,
                )
                if completed:
                    await enrichment_repo.mark_completed_batch(completed)
                await enrichment_repo.mark_failed(failed)
                await session.commit()

                count += len(completed)
                failed_count += len(failed)
                pbar.set_postfix(failed=failed_count, events=event_count)
                pbar.update(len(completed) + len(failed))

    logger.success(f"Extracted {event_count} events from {count} text files ({failed_count} failed)")
    return count
