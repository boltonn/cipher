import re
from typing import Literal
from urllib.parse import quote

from fastapi import HTTPException, Response
from fastapi.responses import RedirectResponse, StreamingResponse

from cipher.utils.uri import file_size, iter_range, presigned_url, read_bytes

_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


def download_uri(uri: str) -> bytes:
    """Download the content from the given URI."""
    return read_bytes(uri)


def content_disposition(*, filename: str, disposition: Literal["inline", "attachment"]) -> str:
    """A Content-Disposition header that survives spaces, quotes and non-ASCII names (RFC 6266)."""
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "'").replace("?", "_")
    return f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def parse_range(*, header: str | None, size: int) -> tuple[int, int] | None:
    """The inclusive byte span a single-range `Range` header asks for; None means send the whole file.

    Raises:
        HTTPException: 416 when the range is outside the file.
    """
    match = _RANGE.match(header.strip()) if header else None
    if match is None or match.groups() == ("", ""):
        return None
    first, last = match.groups()
    if first == "":
        start, end = max(size - int(last), 0), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise HTTPException(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    return start, end


def file_response(
    *,
    uri: str,
    media_type: str | None,
    filename: str,
    range_header: str | None,
    presign_seconds: int = 0,
    disposition: Literal["inline", "attachment"] = "attachment",
) -> Response:
    """Serve a stored file with HTTP Range support, so viewers (pdf.js) can fetch just the parts they draw.

    With `presign_seconds` > 0 an S3 file is a redirect to a presigned url instead, and the browser reads
    the bucket directly (the bucket's CORS must allow `Range` and expose `Content-Range`/`Accept-Ranges`).

    Args:
        uri: Where the file lives.
        media_type: Its MIME type.
        filename: Name for Content-Disposition.
        range_header: The request's `Range` header.
        presign_seconds: Lifetime of an S3 presigned redirect; 0 always streams through the API.
        disposition: `inline` to display in the browser, `attachment` to download.
    """
    if presign_seconds > 0 and (url := presigned_url(uri, expires_seconds=presign_seconds)):
        return RedirectResponse(url, status_code=307, headers={"Cache-Control": "no-store"})
    size = file_size(uri)
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": content_disposition(filename=filename, disposition=disposition),
        "Cache-Control": "private, max-age=3600",
    }
    span = parse_range(header=range_header, size=size)
    start, end = span or (0, size - 1)
    headers["Content-Length"] = str(end - start + 1 if size else 0)
    if span is not None:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    body = iter_range(uri, start=start, end=end) if size else iter(())
    return StreamingResponse(body, status_code=206 if span else 200, media_type=media_type, headers=headers)
