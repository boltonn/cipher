# Fixes worth porting

Small fixes that aren't features but that the target codebase probably has too. Newest first.

| Date | Fix | Files | Check in the target |
|---|---|---|---|
| 2026-12-06 | Person page loaded each face's full source photo and zoomed with CSS (4.6 MB for one hero). Now face crops: `GET /faces/{id}/thumbnail?size=` (64–1024, default 320) and `GET /faces/{id}/view?maxSide=` (resized JPEG; omit for the original). Hero shows a 640 px crop with a **Full photo** link. | `routes/faces.py` (`_jpeg_response`), `frontend/features/faces/api.ts` (`getFaceViewUrl(id, maxSide?)`, `getFaceThumbnailUrl(id, size?)`), `features/persons/components/person-examples-gallery.tsx`, `create-person-dialog.tsx` (1600 px) | Person page network tab shows no `/view` requests |
| 2026-12-06 | Face queries picked one file per image with `DISTINCT ON (sha256)` over the **whole** `file` table (0.7 s at 550k files, growing with every load). Now per-face LATERAL lookups for the file uri and the top pending face match. | `repositories/face.py` `_joined_for_public` | `/persons/{id}/representative-faces` and `POST /faces` take tens of ms |
| 2026-12-06 | Partial "pending" indexes written with `status = 'pending'` while non-native enums store `'PENDING'`, so they matched nothing: `idx_face_match_pending`, `ix_entity_match_pending` (0077), `ix_entity_relationship_candidate_pending` (0075). | `tables/face_match.py`, `tables/entity_match.py`, `tables/entity_relationship_candidate.py`, migrations 0075 + 0077 | `SELECT indexdef FROM pg_indexes WHERE indexdef ~ '''[a-z_]+''::text'` and compare with `SELECT DISTINCT status` |
