"""Files the analyst attaches to a chat message: read for the model, kept with the chat, never added to a dataset.

The browser sends each attachment inline with its message (and again with the history on later turns). Each file
is typed like any ingested file (filetyper: magic bytes, then the name's extension) and read once, cached by
content: `document`s and `email`s as their text, `table`s as markdown tables, and scanned pages (image-only PDF
pages, Office files that are only pictures, photos of pages) by OCR. A model that can see images also gets the
scanned pages themselves. The model gets the first `ATTACHMENT_CHARS` characters with the message and reads on with
`read_attachment`. `search_faces` finds an attached photo's people in the datasets, `search_images` its look-alikes.
"""

import asyncio
import hashlib
import io
import os
import re
import tempfile
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import kreuzberg
from filetyper.models.magic import MagicNumberFilterTyper
from loguru import logger
from pydantic_ai import RunContext
from pydantic_ai.framing import register_tag, wrap
from pydantic_ai.messages import BinaryContent, ModelMessage, ModelRequest, UserContent, UserPromptPart
from pydantic_ai.models import Model
from pyocr.pages import page_count, render_pages, unreadable_pages
from pyocr.schemas import OcrRequest
from pyparse.parsers.email import parse_email
from pytabular.reader import open_table

from cipher.api.agent.deps import Attachment, ChatDeps
from cipher.schemas.content.email import EmailBase
from cipher.schemas.interaction.chat import AttachmentReading
from cipher.utils.models import ModelFile, model_path

# Up front, attached files share a fifth of the model's context window, capped (they are resent every turn;
# providers cache them): whole documents for Claude, GPT and Gemini, the opening of each for local Gemma.
ATTACHMENT_SHARE = 1 / 5
MAX_UP_FRONT_CHARS = 400_000
MIN_UP_FRONT_CHARS = 4_000
# Up front when the model's window is unknown (and what the chip quotes before a model is picked).
ATTACHMENT_CHARS = 12_000
CHARS_PER_TOKEN = 2.3
# Past this a file is a dataset, not something to page through in a chat: reading stops here.
MAX_TEXT_CHARS = 2_000_000
DATASET_SIZED_CHARS = 300_000
# Scanned pages sent as images to a model that sees them (each is sent again on every later turn).
SHOWN_PAGES = 10
MAX_OCR_PAGES = 50
OCR_WORKERS = 4
PAGE_IMAGE_SIDE = 1600
# Smaller pictures inside an Office file are logos and icons, not scanned pages.
MIN_SCAN_SIDE = 300
# OCR of a photo counts as text only with at least this many word characters.
MIN_OCR_WORD_CHARS = 20

# Filetype groups chat can't read: they belong in a dataset (an archive is unpacked by the pipeline).
DATASET_ONLY_GROUPS = frozenset({"archive", "audio", "video", "executable"})
# Filetypes every model provider takes as an image; other pictures (TIFF, HEIC, BMP) are sent as JPEG.
WEB_IMAGE_FILETYPES = frozenset({"png", "jpeg", "gif", "webp"})
RASTER_FORMATS = frozenset({"png", "jpeg", "jpg", "tiff", "tif", "bmp", "gif", "webp"})

_ATTACHMENT_TAG = register_tag("attachment")
_WORD_CHAR_RE = re.compile(r"\w", re.UNICODE)
_file_typer = MagicNumberFilterTyper()
_CONTENTS: OrderedDict[str, "AttachmentContent"] = OrderedDict()
_CACHED_CONTENTS = 32
_ocr_engine = None
_ocr_lock = asyncio.Lock()


@dataclass(frozen=True)
class AttachmentContent:
    """What was read from one attached file."""

    text: str
    pages: list[bytes]
    """JPEGs of the scanned pages (or of a picture providers can't take) for a model that sees images."""
    page_count: int | None = None
    scanned_page_count: int = 0
    is_cut: bool = False
    """Reading stopped at `MAX_TEXT_CHARS`."""
    note: str | None = None


def _text_layer_only(**options: Any) -> kreuzberg.ExtractionConfig:
    """Extraction from the text layer only (OCR runs separately); `disable_ocr` is missing from kreuzberg's stubs."""
    config: dict[str, Any] = {"disable_ocr": True, **options}
    return kreuzberg.ExtractionConfig(**config)


def typed_attachment(*, number: int, name: str, media_type: str, data: bytes) -> Attachment:
    """An attachment with its filetype and filetype group, typed as `load-files` types a file."""
    info = (
        _file_typer.infer_bytes(data)
        or _file_typer.match_extension(Path(name).suffix)
        or _file_typer.map_mime_type_to_filetype_info(media_type)
    )
    return Attachment(
        number=number,
        name=name,
        media_type=info["mime_type"] or media_type,
        data=data,
        filetype=info["filetype"],
        filetype_group=info["filetype_group"],
    )


def attachments_in(messages: list[ModelMessage]) -> list[Attachment]:
    """Every file attached in the conversation, numbered from 1 in the order they were sent."""
    files = [
        item
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
        for item in part.content
        if isinstance(item, BinaryContent)
    ]
    return [
        typed_attachment(number=i, name=file.identifier, media_type=file.media_type, data=file.data)
        for i, file in enumerate(files, start=1)
    ]


async def attachment_content(attachment: Attachment) -> AttachmentContent:
    """Everything read from the file, cached by content (the chip's preview warms it for the chat)."""
    key = hashlib.sha256(attachment.data).hexdigest()
    if (content := _CONTENTS.get(key)) is None:
        content = await _read(attachment)
        _CONTENTS[key] = content
        if len(_CONTENTS) > _CACHED_CONTENTS:
            _CONTENTS.popitem(last=False)
    return content


async def attachment_reading(attachment: Attachment, *, context_window: int | None = None) -> AttachmentReading:
    """The chip's summary of what chat will read from the file, for a model with this context window."""
    content = await attachment_content(attachment)
    return AttachmentReading(
        name=attachment.name,
        filetype=attachment.filetype,
        filetype_group=attachment.filetype_group,
        char_count=len(content.text),
        chars_up_front=up_front_chars(context_window, documents=1),
        page_count=content.page_count,
        scanned_page_count=content.scanned_page_count,
        is_readable=bool(content.text.strip() or content.pages or attachment.filetype in WEB_IMAGE_FILETYPES),
        is_dataset_sized=(
            attachment.filetype_group in DATASET_ONLY_GROUPS
            or content.is_cut
            or len(content.text) > DATASET_SIZED_CHARS
        ),
        note=content.note,
    )


def text_from(text: str, start_offset: int) -> tuple[int, str]:
    """`(start, text)` from the start of the line holding `start_offset`, led by its table's header rows if any."""
    start = text.rfind("\n", 0, max(start_offset, 0)) + 1
    divider = text.rfind("\n| ---", 0, start)
    if divider < 0 or "\n\n" in text[divider:start]:
        return start, text[start:]
    header_start = text.rfind("\n", 0, divider) + 1
    header = text[header_start : text.find("\n", divider + 1) + 1]
    return start, header + text[start:] if start >= header_start + len(header) else text[start:]


def up_front_chars(context_window: int | None, *, documents: int) -> int:
    """Characters of each attached document the model gets with the message, from its context window."""
    if not context_window:
        return ATTACHMENT_CHARS
    total = min(int(context_window * CHARS_PER_TOKEN * ATTACHMENT_SHARE), MAX_UP_FRONT_CHARS)
    return max(total // max(documents, 1), MIN_UP_FRONT_CHARS)


def _opening(text: str, *, number: int, limit: int) -> str:
    """The text cut to `limit` at a line end, with how to read on."""
    if len(text) <= limit:
        return text
    end = text.rfind("\n", int(limit * 0.85), limit)
    end = end if end > 0 else limit
    return (
        f"{text[:end]}\n[Characters 0-{end:,} of {len(text):,}. "
        f"read_attachment(number={number}, start_offset={end}) reads on.]"
    )


async def _read(attachment: Attachment) -> AttachmentContent:
    try:
        match attachment.filetype_group:
            case group if group in DATASET_ONLY_GROUPS:
                return AttachmentContent(
                    text="", pages=[], note=f"Chat can't open {group} files: add it as a dataset to read it."
                )
            case "image":
                return await _read_image(attachment)
            case "email":
                email = await asyncio.to_thread(parse_email, attachment.data, filetype=attachment.filetype)
                return _capped(_email_text(email), pages=[])
            case "table":
                suffix = f".{Path(attachment.name).suffix.lstrip('.') or attachment.filetype}"
                return _capped(await asyncio.to_thread(_table_text, attachment.data, suffix=suffix), pages=[])
        if attachment.filetype == "pdf":
            return await _read_pdf(attachment.data)
        return await _read_document(attachment)
    except Exception as exc:  # noqa: BLE001 -- an unreadable file is reported to the model, not a failed turn
        logger.warning(f"Couldn't read chat attachment {attachment.name} ({attachment.filetype}): {exc}")
        return AttachmentContent(text="", pages=[], note=f"Couldn't read this file ({type(exc).__name__}).")


def _capped(text: str, *, pages: list[bytes], **fields) -> AttachmentContent:
    text = text.strip()
    if len(text) <= MAX_TEXT_CHARS:
        return AttachmentContent(text=text, pages=pages, **fields)
    return AttachmentContent(text=text[:MAX_TEXT_CHARS], pages=pages, is_cut=True, **fields)


async def _read_pdf(data: bytes) -> AttachmentContent:
    """The text layer page by page, with OCR for the pages that are scans."""
    result = await kreuzberg.extract_bytes(
        data,
        "application/pdf",
        _text_layer_only(pages=kreuzberg.PageConfig(extract_pages=True)),
    )
    layer = {page["page_number"]: page["content"].strip() for page in result.pages or []}
    total = await asyncio.to_thread(page_count, data)
    scanned = await asyncio.to_thread(unreadable_pages, data)
    ocr, note = await _ocr(data, suffix=".pdf", pages=scanned[:MAX_OCR_PAGES])
    texts = [
        (f"[Page {number}]\n" if total > 1 else "") + (ocr[number] if number in ocr else layer.get(number, ""))
        for number in range(1, total + 1)
    ]
    pages = await asyncio.to_thread(_jpegs, data, scanned[:SHOWN_PAGES])
    return _capped("\n\n".join(texts), pages=pages, page_count=total, scanned_page_count=len(scanned), note=note)


async def _read_document(attachment: Attachment) -> AttachmentContent:
    """Office, text and markup files; one that is only pictures (a scan saved as Word) is read by OCR."""
    data, media_type = attachment.data, attachment.media_type
    result = await kreuzberg.extract_bytes(data, media_type, _text_layer_only())
    if result.content.strip():
        return _capped(result.content, pages=[])
    with_images = await kreuzberg.extract_bytes(
        data,
        media_type,
        _text_layer_only(images=kreuzberg.ImageExtractionConfig(extract_images=True)),
    )
    scans = [
        image["data"]
        for image in with_images.images or []
        if min(image.get("width") or 0, image.get("height") or 0) >= MIN_SCAN_SIDE
        and not image.get("is_mask")
        and str(image.get("format", "")).lower() in RASTER_FORMATS
    ][:MAX_OCR_PAGES]
    if not scans:
        return AttachmentContent(text="", pages=[], note="No text found in this file.")
    texts, notes = [], []
    for scan in scans:
        ocr, note = await _ocr(scan, suffix=".img", pages=None)
        texts.append("\n\n".join(ocr.values()))
        notes.append(note)
    pages = [jpeg for scan in scans[:SHOWN_PAGES] for jpeg in await asyncio.to_thread(_jpegs, scan, [1])]
    marked = [f"[Picture {i}]\n{text}" if len(scans) > 1 else text for i, text in enumerate(texts, start=1)]
    return _capped(
        "\n\n".join(marked),
        pages=pages,
        page_count=len(scans),
        scanned_page_count=len(scans),
        note=next(filter(None, notes), None),
    )


async def _read_image(attachment: Attachment) -> AttachmentContent:
    """Text read from a photo of a page (empty for a picture without words); TIFF frames are pages."""
    data = attachment.data
    total = await asyncio.to_thread(page_count, data)
    ocr, note = await _ocr(data, suffix=".img", pages=list(range(1, min(total, MAX_OCR_PAGES) + 1)))
    texts = [ocr[n] for n in sorted(ocr) if len(_WORD_CHAR_RE.findall(ocr[n])) >= MIN_OCR_WORD_CHARS]
    is_web = attachment.filetype in WEB_IMAGE_FILETYPES
    pages = [] if is_web else await asyncio.to_thread(_jpegs, data, list(range(1, min(total, SHOWN_PAGES) + 1)))
    return _capped(
        "\n\n".join(texts),
        pages=pages,
        page_count=total if total > 1 else None,
        scanned_page_count=len(texts),
        note=note,
    )


def _jpegs(source: bytes, pages: list[int]) -> list[bytes]:
    if not pages:
        return []
    images = []
    for _, image in render_pages(source, pages=pages, max_side=PAGE_IMAGE_SIDE):
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
        images.append(buffer.getvalue())
    return images


async def _ocr(source: bytes, *, suffix: str, pages: list[int] | None) -> tuple[dict[int, str], str | None]:
    """`({page: text}, note)`: OCR of the pages with Indra OCR on this machine's CPU, or why it couldn't run."""
    global _ocr_engine
    if pages == []:
        return {}, None
    try:
        async with _ocr_lock:
            if _ocr_engine is None:
                from pyocr.indra import IndraOcr

                _ocr_engine = IndraOcr(
                    workers=min(OCR_WORKERS, os.cpu_count() or 1), model_dir=model_path(ModelFile.INDRA_OCR)
                )
        with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
            handle.write(source)
            handle.flush()
            response = await _ocr_engine.ocr(Path(handle.name), OcrRequest(pages=pages))
        return {page.page_number: page.markdown.strip() for page in response.pages}, None
    except Exception as exc:  # noqa: BLE001 -- without OCR the pages still go to a model that sees images
        logger.warning(f"Chat attachment OCR failed: {exc}")
        if _ocr_engine is not None:
            await _ocr_engine.aclose()
            _ocr_engine = None
        if isinstance(exc, RuntimeError) and "not installed" in str(exc):
            return {}, "Scanned pages weren't read: OCR isn't installed on this server (pyocr[indra])."
        return {}, f"Scanned pages weren't read: OCR failed ({type(exc).__name__})."


def _table_text(data: bytes, *, suffix: str) -> str:
    """Each sheet as a markdown table, its first row the header; blank rows dropped."""
    with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(data)
        handle.flush()
        source = open_table(handle.name)
        sheets, size = [], 0
        for sheet in source.sheets():
            lines = list(_markdown_rows(source.iter_rows(sheet=sheet), budget=MAX_TEXT_CHARS - size))
            size += sum(len(line) + 1 for line in lines)
            sheets.append((f"## Sheet: {sheet}\n\n" if sheet else "") + "\n".join(lines))
            if size >= MAX_TEXT_CHARS:
                break
    return "\n\n".join(sheets)


def _markdown_rows(rows: Iterator[list[str]], *, budget: int) -> Iterator[str]:
    size = 0
    for row in rows:
        if not any(cell.strip() for cell in row):
            continue
        cells = [" ".join(cell.split()).replace("|", "\\|") for cell in row]
        line = f"| {' | '.join(cells)} |"
        if size == 0:
            line += "\n|" + " --- |" * len(cells)
        size += len(line) + 1
        if size > budget:
            return
        yield line


def _email_text(email: EmailBase) -> str:
    meta = email.metadata

    def who(party) -> str:
        return f"{party.name} <{party.value}>" if party.name else party.value

    header = [
        f"Subject: {meta.title or ''}",
        f"From: {who(meta.sent_from)}" if meta.sent_from else None,
        f"To: {', '.join(who(p) for p in meta.sent_to)}" if meta.sent_to else None,
        f"Cc: {', '.join(who(p) for p in meta.cc)}" if meta.cc else None,
        f"Date: {meta.date_sent.isoformat()}" if meta.date_sent else None,
        f"Attachments: {', '.join(a.filename or 'unnamed' for a in email.attachments)}" if email.attachments else None,
    ]
    return "\n".join(filter(None, header)) + "\n\n" + (email.plain or "").strip()


async def read_attachments(ctx: RunContext[ChatDeps], messages: list[ModelMessage]) -> list[ModelMessage]:
    """Put each attachment in the form the model reads: its text, then its pictures when the model can see them.

    Runs before every model request. The first one still has the files as sent, so it keeps them on the deps for
    `search_images` and `read_attachment`. A model that can't see images, or only the latest few
    (`ChatDeps.max_images`), gets a note in place of the pictures it can't see.
    """
    found = attachments_in(messages)
    if not found:
        return messages
    ctx.deps.attachments = found
    contents = [await attachment_content(attachment) for attachment in found]
    shown = _shown_pictures(ctx, found, contents)
    limit = up_front_chars(
        ctx.model.context_window if ctx.model is not None else None,
        documents=sum(1 for content in contents if content.text),
    )
    numbers = iter(zip(found, contents, strict=True))
    rebuilt: list[ModelMessage] = []
    for message in messages:
        if not isinstance(message, ModelRequest):
            rebuilt.append(message)
            continue
        parts = []
        for part in message.parts:
            if isinstance(part, UserPromptPart) and not isinstance(part.content, str):
                content: list[UserContent] = []
                for item in part.content:
                    content.extend(
                        _as_read(item, *next(numbers), shown, limit=limit)
                        if isinstance(item, BinaryContent)
                        else [item]
                    )
                part = replace(part, content=content)
            parts.append(part)
        rebuilt.append(replace(message, parts=parts))
    return rebuilt


def _pictures(item: BinaryContent, attachment: Attachment, content: AttachmentContent) -> list[BinaryContent]:
    if attachment.filetype in WEB_IMAGE_FILETYPES:
        return [item]
    return [BinaryContent(data=page, media_type="image/jpeg") for page in content.pages]


def _shown_pictures(
    ctx: RunContext[ChatDeps], attachments: list[Attachment], contents: list[AttachmentContent]
) -> set[tuple[int, int]]:
    """(attachment number, picture index) of the pictures this request shows: the latest `max_images`."""
    if not isinstance(ctx.model, Model) or not ctx.model.profile.get("supports_image_input", False):
        return set()
    pictures = [
        (attachment.number, index)
        for attachment, content in zip(attachments, contents, strict=True)
        for index in range(1 if attachment.filetype in WEB_IMAGE_FILETYPES else len(content.pages))
    ]
    limit = ctx.deps.max_images
    return set(pictures if limit is None else pictures[-limit:] if limit else [])


def _as_read(
    item: BinaryContent, attachment: Attachment, content: AttachmentContent, shown: set[tuple[int, int]], *, limit: int
) -> list[UserContent]:
    label = {
        "filetype_group": attachment.filetype_group,
        "filetype": attachment.filetype,
        "number": str(attachment.number),
        "name": attachment.name,
    }
    pictures = _pictures(item, attachment, content)
    visible = [picture for index, picture in enumerate(pictures) if (attachment.number, index) in shown]
    notes = [content.note] if content.note else []
    if attachment.is_image:
        notes.append(
            f"search_faces(attachment={attachment.number}) finds its people in the data, "
            f"search_images(attachment={attachment.number}) look-alike pictures."
        )
        if content.text:
            notes.append("Text read from it by OCR follows.")
    elif content.scanned_page_count:
        notes.append(f"{content.scanned_page_count} scanned page(s): their text was read by OCR and may have errors.")
    if pictures:
        notes.append(
            "The picture(s) follow; trust them over OCR text."
            if len(visible) == len(pictures)
            else f"{len(visible)} of {len(pictures)} picture(s) shown in this request; the rest only as text."
        )
    if content.is_cut:
        notes.append(f"Only the first {MAX_TEXT_CHARS:,} characters were read: the file is too long for a chat.")
    body = _opening(content.text, number=attachment.number, limit=limit) if content.text else ""
    if not body and not notes:
        notes.append("No text found in this file.")
    text = "\n".join(notes) + (f"\n\n{body}" if body else "")
    return [wrap(_ATTACHMENT_TAG, text, **label), *visible]
