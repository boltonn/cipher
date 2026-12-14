# Contact details: integration notes

**Built** 2026-12-14. How it works: [entity-resolution.md](../entity-resolution.md) (links step, "Short names
in context").

## What it adds

- **Phones from mail addressed to a person.** Itineraries, bookings, receipts and notices list the customer's
  own phone (`Travelers: Greg Wexley … Home phone: …`, `under the name Greg and phone number …`). In such an
  email, the labelled phone written shortly after the recipient's name is theirs: linked when two or more
  sender domains list it, else an `addressed_to` suggestion.
- **Phone kind.** A person's phone edge carries `attributes.phone_kind` (home / work / mobile / fax) when the
  data's labels agree; analysts set it on the person page.
- **Lived-at dates.** `lives_at` edges use `date_observed_start` / `date_observed_end` as when the person lived
  there: an identity document's issue date, a suggestion's text dates, or an analyst's dates (either may be
  empty) set on the person page.
- **Header handles.** A one-word header name that is its own address's local part (`gwexley04 <gwexley04@…>`)
  is resolved to that address's owner in "Short names in context".
- **Pipelines never overwrite an analyst's edge.** `upsert_relationship` without `reviewed_by` leaves a
  `manual` edge as it is.

## Requires in the target

`has_selector` edges from people to header email addresses (`link_header_selectors`), phone mentions from
`extract-selectors` with offsets into `extracted_text`, `extracted_text.metadata.date_sent`, the
`entity_relationship_candidate` table (`uq_entity_relationship_candidate_triple`), `address_links.py`
(`lives_at`), and `cipher-names` `parse_name` / `share_nickname_root`.

## Data model

No migration. New enum values only: `PhoneKind` (`ontology.py`), `RelationshipCandidateMethod.ADDRESSED_TO`
(stored name `ADDRESSED_TO` fits `method varchar(18)`). `RelatedEntity` gains `relationship_id`,
`date_observed_start`, `date_observed_end`, and its `attributes` are camelCased on the wire.
`RelationshipUpdate` gains `date_observed_start`, `date_observed_end`, `phone_kind` (sent null clears them).

## Files

- pyselectors: new `phone_labels.py` -- `is_phone_label(before)`, `phone_label_kind(before)`.
- cipher-names: `short_name_refers_to` moved into `merge.py` (was `resolve_entities._short_name_refers_to`).
- orchestration: new `phone_links.py` -- `link_addressed_phones`, `label_phone_kinds`; `resolution.py` adds
  the `addressed_phones` step after `address_twins_merged` and `phone_kinds_labelled` last;
  `address_links.py` dates document and address-block `lives_at`; `resolve_entities.py` `_HANDLE_OWNER_SQL`
  in `_resolve_short_names`.
- datastores: `graph.py` `update_relationship` (dates / phone kind, null clears), `upsert_relationship`
  (keeps `manual` edges); `entity.py` and the Elasticsearch `list_related` return edge id and dates;
  `entity_relationship_candidate.py` `resolve` copies `explanation.date_first` / `date_last` onto the edge.
- schemas: `ontology.py` (`PhoneKind`, `has_selector` / `lives_at` descriptions), `entity.py`
  (`RelatedEntity`), `entity_relationship.py` (`RelationshipUpdate`, `ADDRESSED_TO`).
- frontend: `features/entities/components/entity-relationships.tsx` (phone-kind chip, lived span,
  `EdgeDetailsEditor` popover), `features/entities/types.ts` (`PhoneKind`, `RelatedEntity`),
  `features/graph/api.ts` (`updateRelationship`).

## Order and checks

1. Port, then run `cipher resolve-entities --dataset-name <ds>` (the links step runs both new steps).
2. Check: `SELECT method, status, count(*) FROM entity_relationship_candidate WHERE method = 'ADDRESSED_TO'
   GROUP BY 1, 2;` and a person page shows their phone with its kind.

## Gotchas

- Mail between people is skipped on purpose: email signatures and quoted reply headers put the sender's
  numbers next to the reader's name. A number before the name is the sender's letterhead. Both were the
  wrong suggestions in the first dry run on `rag`.
- A phone someone already has, or a pair decided before (a deleted link, a rejected suggestion), is never
  proposed again.
