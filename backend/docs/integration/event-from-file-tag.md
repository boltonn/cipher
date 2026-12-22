# Event from a file tag: integration notes

**Built** 2026-12-21. How it works: [entities.md](../entities.md) (Events).

## What it adds
A file tagged `event` or `travel` always shows an Events section in its side panel, beside the file.
If the file has no event yet, the section opens on a "New event" form (title, type, start/end, all day,
summary). Otherwise it has an Add button. "Suggest from the text" runs the events prompt on the file
(the travel prompt for `travel`) and fills in the form, with people and places, in the annotation
colour. Nothing is stored until the analyst checks it and saves. The saved event is `isVerified`. When
it came from a suggestion it keeps `extractor = llm`, the model and the confidence. The event sheet
then opens to link people and places to entities.

Groups (team, club, class, mailing list) can take part in an event like people and organizations:
the participant picker offers them, `resolve-event-links` matches names to them, and `participant_in`
allows them as the source. Dates with no clock time (all day, or precision coarser than `exact`) are
stored as midnight UTC and shown as that calendar day everywhere (list, sheet, calendar), never shifted
to local time.

## Requires in the target
The LLM events pass (`pyprompt` `extract_events`, `extract_events.py` mapping helpers), `POST /events`,
`POST /events/{id}/participants|places`, the file side panel, `EventDetailSheet`, and the built-in
`event` / `travel` content tags.

## Data model
None.

## Files
- schemas: `graph/event.py` adds `EventSuggestion` (`EventBase` + `participants` + `places` create rows).
- orchestration: `extract_events.py` adds `llm_event_links` (participant/place rows from one LLM event,
  now also used by `persist_llm_events`) and `suggest_file_events` (one file, nothing stored).
- prompts: `pyprompt/prompts/events/v1.md` (version 9) asks for `title` and `summary`, allows groups as
  participants and caps them at 10 (organizers and hosts first; a group once instead of each member, which
  keeps long lists under the 4096-token output cap). `travel_events/v1.md` (version 2) asks for `title` and
  `summary`.
- ontology: `graph/ontology.py` `_EVENT_PARTICIPANT_TYPES` (person, organization, group) is
  `participant_in.allowed_src`. `resolve_event_links.py` matches names against groups too.
- API: `routes/files.py` adds `POST /files/{id}/events/suggestions?isTravelOnly=` (503 when the LLM is
  unreachable).
- frontend, new: `features/events/components/file-event-form.tsx`; `components/time-input.tsx` (typed time
  of day styled like `DatePicker`, replacing the browser's time widget in both event forms).
- frontend, changed: `features/events/types.ts` adds `EVENT_FILE_TAGS`, `EventCreatePayload` and
  `EventSuggestion`. `features/events/api.ts` adds `eventsService.create` and `suggestForFile`, plus
  `useCreateEvent` (creates the event, then its participants and places). `features/events/lib/format.ts`
  adds `combineDateTime`, moved out of `event-detail-sheet.tsx`. `features/events/components/file-events-section.tsx`
  now shows for tagged files and hosts the form. `lib/format.ts` adds `isDateOnly`, `eventDate`,
  `toDateTimeInputs` and `precisionFor`, used by the formatters, `events-calendar.tsx` and both forms.
  `event-detail-sheet.tsx` `LinkEditor` is one `LinkAdder` row per kind (role, picker, Add, all h-8): the
  typed text is the picker's own first choice ("Add as a name:"). `entities/components/entity-picker.tsx`
  adds `textPickLabel`.
- tests: `libs/cipher-orchestration/tests/test_extract_events.py` `test_llm_event_links_*`.

## Config, services, dependencies
The `LLM__*` settings the file summary already uses.

## Order
Schema, orchestration, route, then frontend.

## Check it works
Tag a file with no events `event`. The Events section opens on the form. "Suggest from the text"
fills it in amber within a few seconds on the local LLM. Save it, and the event sheet opens and the
section lists the event. Cancel, and the section stays with "Tagged event, but no event recorded yet"
and an Add button.

## Gotchas
The event's `datasetIds` is the viewed copy's `datasetId`, not every dataset holding the bytes. The
date pickers keep their own typed text, so they are re-keyed only when a suggestion is picked.
