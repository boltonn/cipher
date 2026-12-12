# File range serving: integration notes

**Built** 2026-12-12.

## What it adds
`GET /files/{id}/view` honours HTTP `Range` (206 / 416) and streams from local disk or S3 instead of
reading the whole object into API memory first. The PDF viewer reads large PDFs on demand: pdf.js
fetches only the byte ranges of the pages and thumbnails it draws, so opening a big PDF from S3 no
longer waits for the whole file. Optionally, S3 files are served by a redirect to a presigned url.

## Requires in the target
`cipher.utils.uri` (UPath over fsspec; `s3fs` via `cipher-utils[aws]` for S3), the files route with
`get_accessible_file`, and the react-pdf `PDFViewer` (`components/viewers/pdf-viewer.tsx`).

## Data model
None.

## Files
- `libs/cipher-utils/src/cipher/utils/uri.py`: new `file_size`, `iter_range` (S3 block size capped
  at the range so a small range is a small GET), `presigned_url`.
- `api/src/cipher/api/utils.py`: new `content_disposition` (RFC 6266, non-ASCII names), `parse_range`,
  `file_response` (Range-aware `StreamingResponse`, or 307 to a presigned url).
- `api/src/cipher/api/routes/files.py`: `/{id}/view` takes the `Range` header and returns
  `file_response(...)` in the threadpool; module-level `_settings = ApiSettings()`.
- `api/src/cipher/api/settings.py`: `file_presign_seconds` (default 0).
- `api/src/cipher/api/main.py`: `CORSMiddleware(expose_headers=[Accept-Ranges, Content-Range,
  Content-Length, Content-Disposition])`.
- `api/tests/test_file_response.py`: new.
- `frontend/components/viewers/pdf-viewer.tsx`: props `loadOnDemand` (adds
  `disableAutoFetch`/`disableStream`/`rangeChunkSize: 256 KiB` to the pdf.js options) and
  `autoOpenThumbnailSidebar` (opens the sidebar in the load handler for multi-page documents).
- `frontend/features/files/components/file-viewer-content.tsx`: `PdfWithThumbnails` no longer remounts
  the viewer by `key` after load (that fetched every multi-page PDF twice); passes
  `autoOpenThumbnailSidebar={sidebarFitsInline}` and `loadOnDemand` above 4 MiB.
- `frontend/features/files/file-preview-limits.ts`: `getMaxPreviewBytes(group, filetype)`; PDFs cap at 2 GiB.

## Config, services, dependencies
`FILE_PRESIGN_SECONDS` (0 = stream through the API). With it on, the bucket's CORS must allow the
frontend origin, method GET, header `Range`, and expose `Content-Range`, `Accept-Ranges`, `Content-Length`.

## Order
1. `uri.py` helpers. 2. `api/utils.py` + route + CORS `expose_headers`. 3. Frontend viewer props and caller.

## Check it works
- `curl -s -D - -o /dev/null -H "Range: bytes=0-1023" $API/files/<pdf id>/view` → `206`,
  `content-range: bytes 0-1023/<size>`; `Range: bytes=<size>-` → `416`.
- Open a multi-page PDF over 4 MiB: the network panel shows several `206` requests, not one `200`
  carrying the whole file, and only one load of the document.

## Gotchas
- Without `expose_headers`, a cross-origin frontend (`NEXT_PUBLIC_API_URL` on another port) cannot read
  `Accept-Ranges`, and pdf.js silently falls back to downloading everything.
- `disableAutoFetch` alone does nothing while streaming is on: the stream itself reads the whole file.
  On-demand loading needs `disableStream: true` as well.
- A compressing middleware (gzip) in front of the route breaks ranges; don't add one for this path.
- PDFs that aren't linearized keep their index at the end, so pdf.js's first range is the tail; that's fine.
