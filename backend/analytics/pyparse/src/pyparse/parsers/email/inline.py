"""Inline images: parts the HTML body shows through ``cid:`` links (signature logos, pasted screenshots).

A mail client shows these in the body and does not list them as attachments.
"""

import base64
import re
from urllib.parse import unquote

_CID_RE = re.compile(r"""cid:([^"'\s>)]+)""", re.IGNORECASE)
MAX_EMBEDDED_BYTES = 2_000_000

_IMAGE_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"GIF8": "image/gif",
    b"BM": "image/bmp",
}

type ContentIdParts = dict[str, tuple[str, bytes]]
"""Parts with a Content-ID, keyed by ``content_id_key``: (MIME type, bytes)."""


def data_uri_mime_type(*, declared: str, data: bytes) -> str:
    """The declared type, or the type the bytes show when a sender wrote a wildcard or non-image one (``image/*``)."""
    if declared.startswith("image/") and "*" not in declared:
        return declared
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((mime for magic, mime in _IMAGE_SIGNATURES.items() if data.startswith(magic)), declared)


def content_id_key(raw: str | None) -> str | None:
    """A Content-ID header (``<image001.png@01D5...>``) as the key its ``cid:`` links use."""
    return (raw or "").strip().strip("<>").lower() or None


def resolve_inline_images(
    html: str | None, parts: ContentIdParts, *, embed: bool = False
) -> tuple[str | None, set[str]]:
    """The Content-IDs the HTML shows inline, and (when ``embed``) the HTML with those links as ``data:`` URIs.

    Args:
        html: The email's HTML body.
        parts: The email's parts that carry a Content-ID.
        embed: Swap each ``cid:`` link for its image so the body renders on its own
            (images over ``MAX_EMBEDDED_BYTES`` keep their link).

    Returns:
        The HTML, and the Content-ID keys it shows.
    """
    if not html or not parts:
        return html, set()
    shown: set[str] = set()

    def swap(match: re.Match[str]) -> str:
        key = unquote(match.group(1)).lower()
        if (found := parts.get(key)) is None:
            return match.group(0)
        shown.add(key)
        mime_type, data = found
        if not embed or len(data) > MAX_EMBEDDED_BYTES:
            return match.group(0)
        return f"data:{data_uri_mime_type(declared=mime_type, data=data)};base64,{base64.b64encode(data).decode()}"

    resolved = _CID_RE.sub(swap, html)
    return (resolved if embed else html), shown
