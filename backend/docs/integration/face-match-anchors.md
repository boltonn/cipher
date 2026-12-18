# Face match anchors, suggested reference photos and face status: integration notes

**Built** 2026-12-17. How it works: [entities.md §6](../entities.md#6-faces-and-persons).

## What it adds
Face matching searches from each person's reference faces **and** the average of their analyst-verified
faces plus up to five varied ones, so a person with one unusual reference photo still gets their other
photos proposed (one person: 4% → 99% of their own verified faces found, no wrong matches). The person page
suggests better reference photos and a better primary. A face's status now says who put it on the person
(Verified = analyst, Matched = machine, in amber) instead of copying the person's verified flag, and the
name under a face card links to the person.

## Requires in the target
`face` (with `embedding`, `quality_score`, `assignment_method`, `is_representative`, `is_primary`),
`face_match`, `match-faces`, the person page's photo gallery (`person-examples-gallery.tsx`) and the face
grid card (`face-card.tsx`). Confirming a match must set `assignment_method = manual` (it does in
`face_match.resolve_match`), or confirmed faces will show as Matched.

## Data model
None. No migration.

## Files
- **datastores** (new) `cipher/datastores/face_anchors.py`: `average_face`, `pick_varied_faces` (numpy;
  most typical first, then farthest-point, quality floor 0.5), `PRIMARY_SUGGESTION_MARGIN` 0.05.
- **datastores** `postgres/repositories/face.py`: `representative_faces()` replaced by
  `match_anchors(person_id=, verified_only=)` → `(person_id, embedding)`; new `_verified_faces`,
  `suggest_representatives(person_id)`, `potential_matches_for_person(person_id, ...)`;
  `get_potential_person_matches` now takes an **embedding** (positional) plus `exclude_face_id=` instead of
  a `face_id`. `_to_face_public` / `_joined_for_public` / `_row_to_similarity_result` lose the
  `person.is_verified` column.
- **datastores** `base/face.py` `face_public`: no `is_verified` argument; `VERIFIED` when `person_id` and
  `assignment_method == MANUAL`. `elasticsearch/repositories/face.py` `_ROWS` / `_build`: same.
- **schemas** `identity/face.py`: `FaceRepresentativeSuggestions` (`faces`, `primary_face_id`);
  `FaceStatus` and `FaceRepresentativeUpdate` docstrings.
- **orchestration** `match_faces.py`: loops `match_anchors` and passes the embedding.
- **API** `routes/persons.py`: `_propose_potential_matches(person_id, ...)` (no reference face id) calls
  `potential_matches_for_person`; new `GET /persons/{id}/suggested-representatives`.
- **frontend** `features/faces/types.ts` (`FaceRepresentativeSuggestions`), `features/persons/api.ts`
  (`getSuggestedRepresentatives`), `hooks/use-persons.ts` (`usePersonSuggestedRepresentatives`),
  `components/person-examples-gallery.tsx` (`suggestions` prop: amber dashed thumbnails after the
  reference photos, Sparkles dot on the suggested primary, hero shows Suggested / Suggested primary, `+`
  adds as reference photo, star sets primary), `app/(app)/persons/[id]/page.tsx` (passes it),
  `features/faces/components/face-card.tsx` (Matched badge always amber; name is a `Link` to
  `/persons/{id}`, the candidate's for a pending match, "Unnamed person" when unnamed).
- **tests** `cipher-datastores/tests/test_face_anchors.py`.
- **docs** `docs/entities.md` §6, `docs/cli.md` (`match-faces`).

## Config, services, dependencies
None new (numpy already comes with pgvector).

## Order
1. Copy `face_anchors.py`, the schema model and the repository methods; switch `match-faces` and the
   person routes to them.
2. Change `face_public` and its callers (Postgres and Elasticsearch).
3. Frontend: types, api, hook, gallery, page, face card.
4. Run `cipher match-faces` per dataset to propose what the new anchors find.
5. If faces are read from Elasticsearch (`DATASTORE__OVERRIDES` has `face`), re-sync faces: the indexed
   `listed` document carries the old status.

## Check it works
- `GET /api/persons/{id}/suggested-representatives` for a person with verified faces returns faces, and
  `primaryFaceId` when the current primary is atypical.
- `match-faces` logs `anchors` > the number of representative faces.
- A face confirmed from a match shows **Verified**; a clustering-assigned face on a verified person shows
  **Matched** in amber; the card's name opens the person page.

## Gotchas
- A person with no verified faces (clustering-made) is matched from its representative faces only, as before.
- The anchors are recomputed each call from every verified face of the person (one query per person);
  fine at thousands of faces per person, cache it if a person reaches far more.
