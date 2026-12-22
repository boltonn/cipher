"""Pure-logic tests for event extraction: timezone-aware parsing + dedup keys."""

from datetime import datetime, timedelta

from cipher.orchestration.extract_events import (
    _cal_participant,
    _dedup_keys,
    _in_gate_sample,
    _parse_iso,
    _to_event_create,
    event_gate_score,
    llm_event_links,
)
from cipher.schemas.content.email import NamedParticipant, ParticipantType
from cipher.schemas.graph.event import EventSensitivity, EventType
from cipher.schemas.graph.event_participant import EventParticipantRole, RsvpStatus
from cipher.schemas.graph.event_place import EventPlaceRole


def test_parse_iso_localizes_naive_to_named_tz():
    dt = _parse_iso("2026-09-15T10:00:00", tz="Europe/Berlin")
    assert dt is not None
    assert dt.utcoffset() == timedelta(hours=2)  # CEST, not UTC
    assert dt.hour == 10


def test_parse_iso_naive_without_tz_falls_back_to_utc():
    dt = _parse_iso("2026-09-15T10:00:00")
    assert dt is not None
    assert dt.utcoffset() == timedelta(0)


def test_parse_iso_keeps_explicit_offset():
    dt = _parse_iso("2026-09-12T18:05:00-04:00", tz="Europe/Berlin")
    assert dt is not None
    assert dt.utcoffset() == timedelta(hours=-4)


def test_dedup_keys_collide_on_uid_or_title_date():
    start = datetime(2026, 9, 15, 10, 0)
    ics = _dedup_keys(title="Weekly sync", date_start=start, event_type=EventType.MEETING, place=None, uid="u-1")
    llm = _dedup_keys(title="weekly  SYNC", date_start=start, event_type=EventType.MEETING, place=None, uid=None)
    assert ics & llm  # same normalized title + day
    assert "uid:u-1" in ics


def test_dedup_keys_place_variant():
    start = datetime(2026, 9, 12, 0, 0)
    a = _dedup_keys(title="Trip A", date_start=start, event_type=EventType.TRAVEL, place="Berlin (BER)", uid=None)
    b = _dedup_keys(
        title="Totally different", date_start=start, event_type=EventType.TRAVEL, place="berlin (ber)", uid=None
    )
    assert a & b


def test_cal_participant_reads_partstat_and_resource():
    from pyparse.parsers.calendar.ics import ParsedCalendarPerson

    person = ParsedCalendarPerson(name="Mark", email="MARK@x.com", partstat="ACCEPTED", cutype="INDIVIDUAL")
    payload = _cal_participant(person, EventParticipantRole.ATTENDEE)
    assert payload is not None
    assert payload.raw_email == "mark@x.com"
    assert payload.rsvp_status == RsvpStatus.ACCEPTED
    assert payload.is_resource is False

    room = ParsedCalendarPerson(name="Room 4", cutype="ROOM")
    room_payload = _cal_participant(room, EventParticipantRole.ATTENDEE)
    assert room_payload is not None
    assert room_payload.is_resource is True


def test_to_event_create_carries_ical_fields():
    from pyparse.parsers.calendar.ics import ParsedCalendarEvent

    parsed = ParsedCalendarEvent(
        uid="sync-42",
        summary="Weekly sync",
        date_start=datetime(2026, 9, 15, 10, 0),
        event_class="PRIVATE",
        sequence=3,
        recurrence_rule="FREQ=WEEKLY",
        categories=["Work"],
    )
    create = _to_event_create(parsed, dataset_id="d", file_id="f")
    assert create is not None
    assert create.uid == "sync-42"
    assert create.url is None  # events deliberately do not carry a link
    assert create.sequence == 3
    assert create.recurrence_rule == "FREQ=WEEKLY"
    assert create.categories == ["Work"]
    assert create.sensitivity == EventSensitivity.PRIVATE


def test_gate_sample_is_stable_and_near_its_rate():
    file_ids = [f"file-{i}" for i in range(4000)]
    sampled = [f for f in file_ids if _in_gate_sample(f, 0.05)]
    assert sampled == [f for f in file_ids if _in_gate_sample(f, 0.05)]
    assert 120 < len(sampled) < 280
    assert not any(_in_gate_sample(f, 0.0) for f in file_ids)
    assert all(_in_gate_sample(f, 1.0) for f in file_ids)


def test_gate_score_reads_the_participation_label():
    assert event_gate_score({"personal_event": 0.8, "marketing": 0.1}) > event_gate_score(
        {"personal_event": 0.2, "marketing": 0.1}
    )
    assert event_gate_score({}) == 0.0


def test_llm_event_links_resolve_stand_ins_and_default_roles():
    from pyprompt.schemas import LlmEventParticipant, LlmEventPlace, ParsedEvent

    parsed = ParsedEvent(
        title="Dinner",
        participants=[
            LlmEventParticipant(name="me", role="host"),
            LlmEventParticipant(name="you", role="guest"),
            LlmEventParticipant(name="Dana Wexley", role="plus-one"),
        ],
        places=[LlmEventPlace(text=" Harbor Grill ", role="venue"), LlmEventPlace(text=" ", role="venue")],
    )
    author = NamedParticipant(name="Greg Wexley", type=ParticipantType.EMAIL, value="gwexley04@gmail.com")
    participants, places = llm_event_links(parsed, author=author)
    assert [(p.raw_name, p.raw_email, p.role) for p in participants] == [
        ("Greg Wexley", "gwexley04@gmail.com", EventParticipantRole.HOST),
        ("Dana Wexley", None, EventParticipantRole.ATTENDEE),
    ]
    assert [(p.raw_text, p.role) for p in places] == [("Harbor Grill", EventPlaceRole.VENUE)]
