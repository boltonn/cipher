import struct
import zipfile
import zlib
from io import BytesIO

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pyparse.parsers.document import iter_embedded_images
from pyparse.parsers.document.images import _biff_drawing_group, _blips, _emf_bitmap, _wmf_bitmap


def _png(width: int = 48, height: int = 36, *, flat: bool = False, mode: str = "RGB") -> bytes:
    image = Image.new(mode, (width, height), "white")
    if not flat:
        for x in range(width // 2):
            image.putpixel((x, height // 2), 0 if mode in ("1", "L") else (200, 30, 30))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _jpeg(width: int = 60, height: int = 40) -> bytes:
    image = Image.new("RGB", (width, height), "white")
    image.paste((20, 90, 160), (0, 0, width // 2, height))
    out = BytesIO()
    image.save(out, format="JPEG")
    return out.getvalue()


def _dib(width: int = 32, height: int = 24) -> bytes:
    """A packed 24-bit DIB with a coloured left half."""
    row = (bytes([30, 30, 200]) * (width // 2) + bytes([255, 255, 255]) * (width - width // 2)).ljust(
        (width * 3 + 3) // 4 * 4, b"\x00"
    )
    header = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(row) * height, 0, 0, 0, 0)
    return header + row * height


def _zip(parts: dict[str, bytes | str]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        for name, content in parts.items():
            package.writestr(name, content)
    return buffer.getvalue()


def _rels(*targets: str) -> str:
    links = "".join(f'<Relationship Id="rId{n}" Type="image" Target="{target}"/>' for n, target in enumerate(targets))
    return f"<Relationships>{links}</Relationships>"


def test_docx_header_logo_keeps_header_location_and_drops_tiny_and_flat_images():
    logo, photo = _png(), _jpeg()
    data = _zip(
        {
            "word/document.xml": "<w:document/>",
            "word/_rels/document.xml.rels": _rels(
                "media/image1.png", "media/image2.jpeg", "media/flat.png", "media/dot.png"
            ),
            "word/header1.xml": "<w:hdr/>",
            "word/_rels/header1.xml.rels": _rels("media/image1.png"),
            "word/media/image1.png": logo,
            "word/media/image2.jpeg": photo,
            "word/media/flat.png": _png(flat=True),
            "word/media/dot.png": _png(8, 8),
        }
    )
    found = list(iter_embedded_images(data, filetype="docx"))
    assert [(image.filename, image.location) for image in found] == [
        ("image1.png", "word/header1.xml"),
        ("image2.jpg", "word/document.xml"),
    ]
    assert found[0].data == logo


def test_pptx_slide_master_wins_and_external_links_are_ignored():
    data = _zip(
        {
            "ppt/slides/_rels/slide1.xml.rels": _rels("../media/image1.png"),
            "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels("../media/image1.png")
            + '<Relationship Id="x" Type="image" Target="http://example.com/a.png" TargetMode="External"/>',
            "ppt/media/image1.png": _png(),
        }
    )
    assert [(i.filename, i.location) for i in iter_embedded_images(data, filetype="pptx")] == [
        ("image1.png", "ppt/slideMasters/slideMaster1.xml")
    ]


def test_odt_picture_in_styles_is_a_header_image():
    data = _zip(
        {
            "styles.xml": '<office:document-styles><draw:image xlink:href="Pictures/logo.png"/></office:document-styles>',
            "content.xml": "<office:document-content/>",
            "Pictures/logo.png": _png(),
        }
    )
    assert [(i.filename, i.location) for i in iter_embedded_images(data, filetype="odt")] == [
        ("logo.png", "styles.xml")
    ]


def test_same_bytes_twice_come_out_once():
    data = _zip({"word/media/a.png": _png(), "word/media/b.png": _png()})
    assert len(list(iter_embedded_images(data, filetype="docx"))) == 1


def test_pdf_images_by_page_and_full_page_scans_left_out():
    document = pdfium.PdfDocument.new()
    page = document.new_page(600, 800)
    small = pdfium.PdfImage.new(document)
    small.load_jpeg(BytesIO(_jpeg()))
    small.set_matrix(pdfium.PdfMatrix().scale(120, 80).translate(40, 680))
    page.insert_obj(small)
    scan = pdfium.PdfImage.new(document)
    scan.load_jpeg(BytesIO(_jpeg(300, 400)))
    scan.set_matrix(pdfium.PdfMatrix().scale(600, 800))
    page.insert_obj(scan)
    page.gen_content()
    out = BytesIO()
    document.save(out)
    found = list(iter_embedded_images(out.getvalue(), filetype="pdf"))
    assert [(image.filename, image.location) for image in found] == [("image-1.jpg", "page-1")]
    assert Image.open(BytesIO(found[0].data)).size == (60, 40)


def _blip(record_type: int, instance: int, body: bytes) -> bytes:
    return struct.pack("<HHI", instance << 4, record_type, len(body)) + body


def test_blip_records_are_found_in_a_stream():
    png, dib = _png(), _dib()
    stream = (
        b"junk"
        + _blip(0xF01E, 0x6E0, b"U" * 16 + b"\xff" + png)
        + b"\x00" * 7
        + _blip(0xF01F, 0x7A9, b"U" * 32 + b"\xff" + dib)
    )
    found = list(_blips(stream))
    assert [kind for kind, _ in found] == ["png", "dib"]
    assert found[0][1] == png
    assert Image.open(BytesIO(found[1][1])).size == (32, 24)


def test_deflated_metafile_blip_is_inflated():
    emf = _emf_with_bitmap()
    stored = zlib.compress(emf)
    header = struct.pack("<I16s8sIBB", len(emf), b"\x00" * 16, b"\x00" * 8, len(stored), 0, 0xFE)
    [(kind, payload)] = list(_blips(_blip(0xF01A, 0x3D4, b"U" * 16 + header + stored)))
    assert (kind, payload) == ("emf", emf)


def test_xls_drawing_group_is_joined_across_continue_records():
    group = b"A" * 10 + b"B" * 10
    workbook = (
        struct.pack("<HH", 0x0809, 2)
        + b"\x00\x00"
        + struct.pack("<HH", 0x00EB, 10)
        + group[:10]
        + struct.pack("<HH", 0x003C, 10)
        + group[10:]
        + struct.pack("<HH", 0x000A, 0)
    )
    assert _biff_drawing_group(workbook) == group


def _emf_with_bitmap() -> bytes:
    dib = _dib()
    bmi, bits = dib[:40], dib[40:]
    fixed = struct.pack("<II", 81, 0) + b"\x00" * 16 + b"\x00" * 24
    offset = len(fixed) + 16 + 16
    record = fixed + struct.pack("<IIII", offset, len(bmi), offset + len(bmi), len(bits)) + b"\x00" * 16 + bmi + bits
    record = record[:4] + struct.pack("<I", len(record)) + record[8:]
    header = struct.pack("<II", 1, 88) + b"\x00" * 32 + b" EMF" + b"\x00" * 44
    eof = struct.pack("<II", 14, 20) + b"\x00" * 12
    return header + record + eof


def test_emf_and_wmf_bitmaps_come_out_without_libreoffice():
    assert Image.open(BytesIO(_emf_bitmap(_emf_with_bitmap()) or b"")).size == (32, 24)
    dib = _dib()
    record_body = struct.pack("<IH", 0xCC0020, 0) + b"\x00" * 16 + dib
    record = struct.pack("<IH", (6 + len(record_body)) // 2, 0x0F43) + record_body
    wmf = struct.pack("<HHHIHIH", 1, 9, 0x300, 0, 0, 0, 0) + record + struct.pack("<IH", 3, 0)
    assert Image.open(BytesIO(_wmf_bitmap(wmf) or b"")).size == (32, 24)


def test_unsupported_filetype_is_an_error():
    with pytest.raises(ValueError, match="No embedded image reader"):
        list(iter_embedded_images(b"", filetype="epub"))


def test_pdf_cmyk_jpeg_is_reencoded_from_pdfium_pixels():
    source = Image.new("RGB", (80, 60), (240, 240, 240))
    source.paste((20, 60, 200), (0, 0, 40, 60))
    cmyk = BytesIO()
    source.convert("CMYK").save(cmyk, format="JPEG")
    document = pdfium.PdfDocument.new()
    page = document.new_page(600, 800)
    image = pdfium.PdfImage.new(document)
    image.load_jpeg(BytesIO(cmyk.getvalue()))
    image.set_matrix(pdfium.PdfMatrix().scale(160, 120).translate(40, 600))
    page.insert_obj(image)
    page.gen_content()
    out = BytesIO()
    document.save(out)
    [found] = list(iter_embedded_images(out.getvalue(), filetype="pdf"))
    assert found.data != cmyk.getvalue()
    with Image.open(BytesIO(found.data)) as extracted:
        assert extracted.format == "JPEG" and extracted.mode == "RGB"
        left, right = extracted.getpixel((10, 30)), extracted.getpixel((70, 30))
    assert isinstance(left, tuple) and isinstance(right, tuple)
    assert left[2] > left[0] + 50 and min(right) > 200
