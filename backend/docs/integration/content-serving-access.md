# Content serving access: integration notes

**Built** 2026-12-18. How it works: [access-control.md](../access-control.md) ("Serving files and images").

## What it adds
Every route that returns bytes or text derived from a file checks the reader's datasets before reading
any content, keyed on what the URL names (file id, sha256, face id). Protected responses are never
`Cache-Control: public`, and the Next.js image optimizer can no longer fetch backend content.

## Requires in the target
Dataset access (`api/src/cipher/api/deps/access.py`: `DatasetAccess`, `require_content_access`) and
row-level security on `face` ([content-table-security.md](content-table-security.md)). Without RLS on
`face`, `get_image_ids` returns hidden faces' images and the 403 from `require_content_access` still holds.

## Data model
None.

## Files
- **API** `api/src/cipher/api/utils.py`: new constant `PRIVATE_IMMUTABLE = "private, max-age=31536000, immutable"`.
- **API** `api/src/cipher/api/routes/faces.py`: `_THUMBNAIL_CACHE_HEADERS` uses `PRIVATE_IMMUTABLE` (was
  `public, ...`; covers `/faces/{id}/thumbnail` and `/faces/{id}/view?maxSide=`). `_require_faces` raises
  404 when none of the requested faces is visible (it used to pass an empty sha256 list to
  `require_content_access`, which allows everything).
- **API** `api/src/cipher/api/routes/images.py`: `/images/{id}/view?maxSide=` caches with `PRIVATE_IMMUTABLE`.
- **API** `api/src/cipher/api/routes/files.py`: `/files/{id}/preview` caches `private, max-age=86400`.
- **Tests** `api/tests/test_content_serving_access.py` (new): sha256 guard, face guard (hidden → 404,
  other dataset → 403), and a source scan that fails on any `public` cache directive under `api/src/cipher/api`.
- **Frontend** `frontend/next.config.ts`: `images: { localPatterns: [{ pathname: "/*", search: "" }], remotePatterns: [] }`
  (dropped the development `remotePatterns` entry for `localhost:8000/api/**`). Every dataset image is
  already `<Image unoptimized>`.
- **Docs** `docs/access-control.md`: "Serving files and images".

## Config, services, dependencies
None. `FILE_PRESIGN_SECONDS` (unchanged, default 0) still turns S3 file views into presigned redirects.

## Order
1. `utils.py` constant, then the three route files.
2. The test.
3. `next.config.ts` (the dev server restarts itself on save).

## Check it works
- `uv run --no-sync pytest api/tests/test_content_serving_access.py`.
- As a user outside a dataset (`-H "X-User-Id: <id>"`): `/images/<sha256 only there>/view` → 403;
  `/faces/<face only there>/thumbnail` and `/files/<file id there>/preview` → 404. Your own content → 200
  with `cache-control: private, ...`.
- `curl "http://localhost:3000/_next/image?url=http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fimages%2F<sha256>%2Fview&w=64&q=75"` → 400;
  `/_next/image?url=/cipher-logo-256.png&w=64&q=75` → 200.

## Gotchas
- `require_content_access(sha256s=[])` allows: a guard that derives sha256s from ids must refuse when
  it found none.
- Dev act-as (`localStorage["cipher.devUserId"]`) is an axios header only; `<img>` loads still run as
  Dev Admin, so check image access with curl.
- A new `next/image` showing dataset content must stay `unoptimized`.
