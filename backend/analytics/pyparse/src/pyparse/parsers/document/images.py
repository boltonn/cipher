"""Images embedded in documents: PDF image objects, Office / OpenDocument package media, legacy Office pictures.

Each distinct image comes out once per document as an `EmbeddedImage`: its bytes, a file name and its
`location`, where in the document it is used:

- OOXML (docx, dotx, pptx, xlsx, xlsb): the part that uses it (`word/header1.xml`,
  `ppt/slideMasters/slideMaster1.xml`); a header, footer or master wins over the body when it is in both.
- OpenDocument (odt, ods, odp): `styles.xml` (headers, footers, master pages) or `content.xml`.
- PDF: the first page that shows it (`page-3`).
- doc, ppt, xls: the OLE stream holding its picture record (`Data`, `WordDocument`, `Pictures`, `Workbook`).

Bytes are kept as stored (PNG, JPEG, GIF, TIFF, BMP). A PDF image that isn't a JPEG is encoded as PNG.
EMF / WMF become PNG: the bitmap inside the metafile when there is one, else rendered by LibreOffice
(`soffice`), which raises `MissingToolError` when it isn't installed. Not kept: images under `min_side`
pixels, one flat colour, 1-bit masks (text a PDF stores as image fragments), a PDF image covering most
of its page (the page itself, which OCR reads), and formats nothing here can read (JPEG XR, PICT, SVG).
"""

import posixpath
import re
import shutil
import struct
import subprocess
import zipfile
import zlib
from collections.abc import Iterator
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import olefile
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from loguru import logger
from PIL import Image, ImageChops, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

OOXML_FILETYPES = frozenset({"docx", "dotx", "pptx", "xlsx", "xlsb"})
ODF_FILETYPES = frozenset({"odt", "ods", "odp"})
OLE_FILETYPES = frozenset({"doc", "ppt", "xls"})
SUPPORTED_FILETYPES = frozenset({"pdf"}) | OOXML_FILETYPES | ODF_FILETYPES | OLE_FILETYPES

STRUCTURAL_PARTS = ("slideMaster", "slideLayout", "notesMaster", "header", "footer", "styles.xml")
KEPT_FORMATS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "TIFF": "tif", "BMP": "png", "MPO": "jpg"}
METAFILE_SUFFIXES = frozenset({".emf", ".wmf"})
SKIPPED_SUFFIXES = frozenset({".wdp", ".jxr", ".hdp", ".pict", ".pct", ".svg", ".bin"})
RELATIONSHIP_TARGET = re.compile(r'<Relationship\b[^>]*?\bTarget="([^"]+)"[^>]*?>')
EXTERNAL_TARGET = re.compile(r'TargetMode="External"')
SOFFICE_TIMEOUT_SECONDS = 60


class MissingToolError(RuntimeError):
    """A system tool needed to read this document is not installed."""


class EmbeddedImage(BaseModel):
    """One image found in a document."""

    model_config = ConfigDict(frozen=True)

    data: bytes = Field(description="The image file's bytes")
    filename: str = Field(description="A file name for it, e.g. image1.png")
    location: str = Field(description="Where in the document it is used: a package part, `page-<n>` or an OLE stream")


def iter_embedded_images(
    data: bytes,
    *,
    filetype: str,
    min_side: int = 32,
    max_images: int = 500,
    max_page_share: float = 0.6,
) -> Iterator[EmbeddedImage]:
    """Yield each distinct image embedded in a document.

    Args:
        data: The document's bytes.
        filetype: Its filetyper name (one of `SUPPORTED_FILETYPES`).
        min_side: Smallest width and height kept, in pixels.
        max_images: Most images yielded for one document; the rest are logged and left out.
        max_page_share: A PDF image covering more of its page than this is the page itself and left out.

    Yields:
        One `EmbeddedImage` per distinct image (by bytes), in document order.

    Raises:
        MissingToolError: A vector EMF / WMF image needs LibreOffice and it isn't installed.
        ValueError: The filetype isn't supported.
    """
    if filetype == "pdf":
        candidates = _pdf_images(data, min_side=min_side, max_page_share=max_page_share)
    elif filetype in OOXML_FILETYPES:
        candidates = _ooxml_images(data)
    elif filetype in ODF_FILETYPES:
        candidates = _odf_images(data)
    elif filetype in OLE_FILETYPES:
        candidates = _ole_images(data, filetype=filetype)
    else:
        raise ValueError(f"No embedded image reader for filetype {filetype!r}")
    seen: set[str] = set()
    for image in candidates:
        if not _is_kept(image.data, min_side=min_side):
            continue
        digest = sha256(image.data).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        if len(seen) > max_images:
            logger.warning(f"More than {max_images} images in one {filetype}; the rest are left out")
            return
        yield image


def _is_kept(data: bytes, *, min_side: int) -> bool:
    try:
        with Image.open(BytesIO(data)) as image:
            return _is_kept_image(image, min_side=min_side)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return False


def _is_kept_image(image: Image.Image, *, min_side: int) -> bool:
    """Big enough, more than one colour and not a 1-bit mask."""
    if min(image.size) < min_side or image.mode == "1":
        return False
    image.draft("L", (64, 64))
    low, high = image.convert("L").getextrema()
    return isinstance(low, int | float) and isinstance(high, int | float) and high - low >= 8


def _image_bytes(data: bytes, *, name: str, location: str) -> EmbeddedImage | None:
    """An image file as stored, re-encoded to PNG when it's BMP, EMF or WMF; None when unreadable."""
    stem, suffix = posixpath.splitext(posixpath.basename(name))
    suffix = suffix.lower()
    if suffix in SKIPPED_SUFFIXES:
        logger.debug(f"Skipped embedded {suffix} image {name} (format not read)")
        return None
    if suffix in METAFILE_SUFFIXES:
        png = _metafile_png(data, suffix=suffix)
        return EmbeddedImage(data=png, filename=f"{stem}.png", location=location) if png else None
    try:
        with Image.open(BytesIO(data)) as image:
            kind = image.format or ""
    except (UnidentifiedImageError, OSError):
        logger.debug(f"Skipped embedded image {name}: not an image Pillow reads")
        return None
    if kind not in KEPT_FORMATS:
        logger.debug(f"Skipped embedded {kind} image {name} (format not kept)")
        return None
    if kind == "BMP":
        return EmbeddedImage(data=_to_png(data), filename=f"{stem}.png", location=location)
    return EmbeddedImage(data=data, filename=f"{stem}.{KEPT_FORMATS[kind]}", location=location)


def _to_png(data: bytes) -> bytes:
    with Image.open(BytesIO(data)) as image:
        out = BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()


# -- OOXML / OpenDocument -----------------------------------------------------------------------------------


def _placement_rank(part: str) -> int:
    name = posixpath.basename(part)
    return 0 if any(name.startswith(prefix) for prefix in STRUCTURAL_PARTS) else 1


def _ooxml_images(data: bytes) -> Iterator[EmbeddedImage]:
    with zipfile.ZipFile(BytesIO(data)) as package:
        names = set(package.namelist())
        used_in: dict[str, str] = {}
        for rels in sorted(name for name in names if name.endswith(".rels") and "/_rels/" in f"/{name}"):
            part = rels.replace("_rels/", "").removesuffix(".rels")
            xml = package.read(rels).decode("utf-8", "ignore")
            for match in RELATIONSHIP_TARGET.finditer(xml):
                if EXTERNAL_TARGET.search(match.group(0)):
                    continue
                target = match.group(1)
                path = target.lstrip("/") if target.startswith("/") else posixpath.join(posixpath.dirname(part), target)
                path = posixpath.normpath(path)
                if "/media/" not in f"/{path}" or path not in names:
                    continue
                if path not in used_in or _placement_rank(part) < _placement_rank(used_in[path]):
                    used_in[path] = part
        media = sorted(name for name in names if "/media/" in f"/{name}" and not name.endswith("/"))
        for path in sorted(media, key=lambda name: (_placement_rank(used_in.get(name, "")), name)):
            image = _image_bytes(package.read(path), name=path, location=used_in.get(path, posixpath.dirname(path)))
            if image is not None:
                yield image


def _odf_images(data: bytes) -> Iterator[EmbeddedImage]:
    with zipfile.ZipFile(BytesIO(data)) as package:
        names = set(package.namelist())
        pictures = sorted(name for name in names if name.startswith("Pictures/") and not name.endswith("/"))
        texts = {
            part: package.read(part).decode("utf-8", "ignore")
            for part in ("styles.xml", "content.xml")
            if part in names
        }
        for path in pictures:
            location = next((part for part, xml in texts.items() if path in xml), "Pictures")
            image = _image_bytes(package.read(path), name=path, location=location)
            if image is not None:
                yield image


# -- PDF --------------------------------------------------------------------------------------------------


def _pdf_images(data: bytes, *, min_side: int, max_page_share: float) -> Iterator[EmbeddedImage]:
    document = pdfium.PdfDocument(data)
    try:
        count = 0
        for index in range(len(document)):
            page = document[index]
            page_area = max(page.get_width() * page.get_height(), 1.0)
            for image_object in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=4):
                try:
                    left, bottom, right, top = image_object.get_bounds()
                    if (right - left) * (top - bottom) / page_area > max_page_share:
                        continue
                    encoded = _pdf_image_file(image_object, min_side=min_side)
                except (pdfium.PdfiumError, OSError, ValueError) as error:
                    logger.debug(f"Skipped an image on page {index + 1}: {error}")
                    continue
                if encoded is None:
                    continue
                count += 1
                payload, extension = encoded
                yield EmbeddedImage(data=payload, filename=f"image-{count}.{extension}", location=f"page-{index + 1}")
    finally:
        document.close()


def _pdf_image_file(image_object: pdfium.PdfImage, *, min_side: int) -> tuple[bytes, str] | None:
    """The image as a file, when kept: an RGB JPEG stream as stored, anything else from pdfium's decoded pixels.

    A CMYK or grayscale JPEG can rely on the PDF's colour space or `Decode` array (inverted CMYK is common), which
    a viewer of the bare stream doesn't apply, so those are re-encoded (as JPEG, like the source) from the pixels.
    """
    width, height = image_object.get_px_size()
    if min(width, height) < min_side:
        return None
    is_jpeg = image_object.get_filters(skip_simple=True) == ["DCTDecode"]
    if is_jpeg:
        stored = bytes(image_object.get_data(decode_simple=True))
        with Image.open(BytesIO(stored)) as source:
            if source.mode == "RGB":
                return stored, "jpg"
    image = image_object.get_bitmap(render=False).to_pil()
    if not _is_kept_image(image, min_side=min_side):
        return None
    out = BytesIO()
    if is_jpeg:
        image.convert("RGB" if image.mode not in ("L", "RGB") else image.mode).save(out, format="JPEG", quality=92)
        return out.getvalue(), "jpg"
    image.save(out, format="PNG")
    return out.getvalue(), "png"


# -- Legacy Office (OLE) ----------------------------------------------------------------------------------

# Office Art BLIP record types: (format, {record instance: number of 16-byte UIDs before the data}).
_BLIP_RECORDS: dict[int, tuple[str, dict[int, int]]] = {
    0xF01A: ("emf", {0x3D4: 1, 0x3D5: 2}),
    0xF01B: ("wmf", {0x216: 1, 0x217: 2}),
    0xF01C: ("pict", {0x542: 1, 0x543: 2}),
    0xF01D: ("jpg", {0x46A: 1, 0x46B: 2, 0x6E2: 1, 0x6E3: 2}),
    0xF02A: ("jpg", {0x46A: 1, 0x46B: 2, 0x6E2: 1, 0x6E3: 2}),
    0xF01E: ("png", {0x6E0: 1, 0x6E1: 2}),
    0xF01F: ("dib", {0x7A8: 1, 0x7A9: 2}),
    0xF029: ("tif", {0x6E4: 1, 0x6E5: 2}),
}
_BLIP_MARKER = re.compile(rb"(?<=[\x00-\xff]{2})[\x1a-\x1f\x29\x2a]\xf0(?=[\x00-\xff]{4})", re.DOTALL)
_OLE_STREAMS = {"doc": ("Data", "WordDocument"), "ppt": ("Pictures",), "xls": ("Workbook", "Book")}
_BIFF_DRAWING_GROUP, _BIFF_CONTINUE = 0x00EB, 0x003C


def _ole_images(data: bytes, *, filetype: str) -> Iterator[EmbeddedImage]:
    with olefile.OleFileIO(data) as ole:
        count = 0
        for stream in _OLE_STREAMS[filetype]:
            if not ole.exists(stream):
                continue
            blob = ole.openstream(stream).read()
            if filetype == "xls":
                blob = _biff_drawing_group(blob)
            for kind, payload in _blips(blob):
                count += 1
                image = _image_bytes(payload, name=f"image-{count}.{kind}", location=stream)
                if image is not None:
                    yield image


def _biff_drawing_group(workbook: bytes) -> bytes:
    """The workbook's drawing group (where its pictures are), joined across CONTINUE records."""
    parts: list[bytes] = []
    offset, in_group = 0, False
    while offset + 4 <= len(workbook):
        record_type, length = struct.unpack_from("<HH", workbook, offset)
        body = workbook[offset + 4 : offset + 4 + length]
        if record_type == _BIFF_DRAWING_GROUP or (in_group and record_type == _BIFF_CONTINUE):
            parts.append(body)
            in_group = True
        else:
            in_group = False
        offset += 4 + length
    return b"".join(parts)


def _blips(blob: bytes) -> Iterator[tuple[str, bytes]]:
    """(format, image file bytes) for every picture record in a stream, found by scanning for record headers."""
    end = 0
    for marker in _BLIP_MARKER.finditer(blob):
        offset = marker.start() - 2
        if offset < end or (found := _blip_at(blob, offset)) is None:
            continue
        kind, payload, end = found
        if payload is not None:
            yield kind, payload


def _blip_at(blob: bytes, offset: int) -> tuple[str, bytes | None, int] | None:
    version_instance, record_type, length = struct.unpack_from("<HHI", blob, offset)
    if record_type not in _BLIP_RECORDS or version_instance & 0xF:
        return None
    kind, instances = _BLIP_RECORDS[record_type]
    uids = instances.get(version_instance >> 4)
    end = offset + 8 + length
    if uids is None or end > len(blob):
        return None
    body = blob[offset + 8 : end]
    if kind in ("emf", "wmf", "pict"):
        return kind, _metafile_blip(body[16 * uids :], kind=kind), end
    return kind, _raster_blip(body[16 * uids + 1 :], kind=kind), end


def _raster_blip(data: bytes, *, kind: str) -> bytes | None:
    signatures = {"png": (b"\x89PNG",), "jpg": (b"\xff\xd8",), "tif": (b"II*\x00", b"MM\x00*")}
    if kind == "dib":
        return _dib_to_bmp(data)
    return data if data.startswith(signatures[kind]) else None


def _metafile_blip(data: bytes, *, kind: str) -> bytes | None:
    """A metafile record's file bytes: a 34-byte header, then the data, deflated unless compression is 0xFE."""
    if len(data) < 34:
        return None
    saved_size, compression = struct.unpack_from("<I", data, 28)[0], data[32]
    stored = data[34 : 34 + saved_size]
    try:
        payload = zlib.decompress(stored) if compression == 0 else stored
    except zlib.error:
        return None
    if kind == "pict":
        logger.debug("Skipped a PICT picture (format not read)")
        return None
    return payload


# -- Metafiles (EMF / WMF) --------------------------------------------------------------------------------

_DIB_HEADER_SIZES = frozenset({12, 40, 52, 56, 108, 124})
# EMF bitmap records -> byte offset of (offBmiSrc, cbBmiSrc, offBitsSrc, cbBitsSrc) within the record.
_EMF_BITMAP_RECORDS = {76: 84, 77: 84, 80: 48, 81: 48}
# WMF bitmap records -> byte offset of the DIB within the record.
_WMF_BITMAP_RECORDS = {0x0F43: 28, 0x0B41: 26, 0x0940: 22, 0x0D33: 24}
_WMF_PLACEABLE = 0x9AC6CDD7


def _metafile_png(data: bytes, *, suffix: str) -> bytes | None:
    """PNG of a metafile: its largest embedded bitmap, else LibreOffice's rendering trimmed to the drawing."""
    bitmap = _emf_bitmap(data) if suffix == ".emf" else _wmf_bitmap(data)
    if bitmap is not None:
        try:
            return _to_png(bitmap)
        except (UnidentifiedImageError, OSError, ValueError):
            logger.debug("A metafile's bitmap didn't decode; rendering the metafile instead")
    return _render_with_soffice(data, suffix=suffix)


def _emf_bitmap(data: bytes) -> bytes | None:
    largest: bytes | None = None
    offset = 0
    while offset + 8 <= len(data):
        record_type, size = struct.unpack_from("<II", data, offset)
        if size < 8 or offset + size > len(data):
            break
        if (fields := _EMF_BITMAP_RECORDS.get(record_type)) and size >= fields + 16:
            bmi_offset, bmi_size, bits_offset, bits_size = struct.unpack_from("<IIII", data, offset + fields)
            record = data[offset : offset + size]
            bmi = record[bmi_offset : bmi_offset + bmi_size]
            bits = record[bits_offset : bits_offset + bits_size]
            if bmi_size and bits_size and len(bmi) == bmi_size and len(bits) == bits_size:
                bmp = _bmp_file(bmi + bits, pixel_offset=bmi_size)
                if largest is None or len(bmp) > len(largest):
                    largest = bmp
        offset += size
    return largest


def _wmf_bitmap(data: bytes) -> bytes | None:
    offset = 22 if len(data) >= 4 and struct.unpack_from("<I", data)[0] == _WMF_PLACEABLE else 0
    if offset + 18 > len(data):
        return None
    offset += struct.unpack_from("<H", data, offset + 2)[0] * 2
    largest: bytes | None = None
    while offset + 6 <= len(data):
        size_words, function = struct.unpack_from("<IH", data, offset)
        size = size_words * 2
        if size < 6 or offset + size > len(data):
            break
        if (dib_at := _WMF_BITMAP_RECORDS.get(function)) and size > dib_at:
            bmp = _dib_to_bmp(data[offset + dib_at : offset + size])
            if bmp is not None and (largest is None or len(bmp) > len(largest)):
                largest = bmp
        offset += size
    return largest


def _dib_to_bmp(dib: bytes) -> bytes | None:
    """A BMP file from a packed DIB (header, colour table, pixels)."""
    if len(dib) < 12:
        return None
    header_size = struct.unpack_from("<I", dib)[0]
    if header_size not in _DIB_HEADER_SIZES:
        return None
    if header_size == 12:
        bit_count = struct.unpack_from("<H", dib, 10)[0]
        palette = (1 << bit_count) * 3 if bit_count <= 8 else 0
    else:
        if len(dib) < 40:
            return None
        bit_count, compression = struct.unpack_from("<HI", dib, 14)
        colours_used = struct.unpack_from("<I", dib, 32)[0]
        palette = (colours_used or (1 << bit_count if bit_count <= 8 else 0)) * 4
        if compression == 3 and header_size == 40:
            palette += 12
    return _bmp_file(dib, pixel_offset=header_size + palette)


def _bmp_file(dib: bytes, *, pixel_offset: int) -> bytes:
    return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + pixel_offset) + dib


@lru_cache(maxsize=256)
def _render_with_soffice(data: bytes, *, suffix: str) -> bytes | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        raise MissingToolError(
            "A vector EMF/WMF image needs LibreOffice to convert: install `libreoffice-draw` "
            "(apt on Ubuntu, dnf on Rocky / RHEL 9) so `soffice` is on PATH"
        )
    with TemporaryDirectory(prefix="pyparse-metafile-") as scratch:
        source = Path(scratch) / f"image{suffix}"
        source.write_bytes(data)
        command = [
            soffice,
            f"-env:UserInstallation={Path(scratch, 'profile').as_uri()}",
            "--headless",
            "--convert-to",
            "png",
            "--outdir",
            scratch,
            str(source),
        ]
        try:
            subprocess.run(command, capture_output=True, timeout=SOFFICE_TIMEOUT_SECONDS, check=True)  # noqa: S603
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            logger.warning(f"LibreOffice couldn't convert a {suffix} image: {error}")
            return None
        rendered = source.with_suffix(".png")
        if not rendered.exists():
            return None
        with Image.open(rendered) as image:
            return _trimmed_png(image)


def _trimmed_png(image: Image.Image) -> bytes | None:
    """The drawing cut out of the white page LibreOffice puts it on."""
    rgb = image.convert("RGB")
    box = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).getbbox()
    if box is None:
        return None
    out = BytesIO()
    image.crop(box).save(out, format="PNG")
    return out.getvalue()
