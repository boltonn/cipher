import zipfile
from io import BytesIO

from pyparse.layout import read_office_zip, write_office_zip

_A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
_P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
SLIDE = (
    f"<p:sld {_A} {_P}><p:cSld><p:spTree><p:sp><p:txBody><a:bodyPr/>"
    '<a:p><a:r><a:rPr lang="ru"/><a:t>Привет, </a:t></a:r><a:r><a:rPr lang="ru" b="1"/><a:t>мир</a:t></a:r></a:p>'
    "<a:p><a:r><a:rPr/><a:t>  </a:t></a:r></a:p>"
    "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
)
STRINGS = (
    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    "<si><t>Отчёт</t></si><si><r><t>Итого: </t></r><r><rPr><b/></rPr><t>сумма</t></r></si></sst>"
)


def _package(parts: dict[str, str]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        for name, xml in parts.items():
            package.writestr(name, xml)
    return buffer.getvalue()


def test_pptx_paragraphs_round_trip_with_formatting():
    data = _package({"ppt/slides/slide1.xml": SLIDE, "ppt/media/image1.png": "PNG"})
    layout = read_office_zip(data, filetype="pptx")
    assert [(s.id, s.text) for s in layout.segments] == [("slide1#p0", "Привет, <s2>мир</s2>")]
    out = write_office_zip(data, {"slide1#p0": "Hello, <s2>world</s2>"}, filetype="pptx")
    assert read_office_zip(out, filetype="pptx").segments[0].text == "Hello, <s2>world</s2>"
    with zipfile.ZipFile(BytesIO(out)) as package:
        assert package.read("ppt/media/image1.png") == b"PNG"
        assert b"normAutofit" in package.read("ppt/slides/slide1.xml")


def test_xlsx_shared_strings_round_trip():
    data = _package({"xl/sharedStrings.xml": STRINGS})
    layout = read_office_zip(data, filetype="xlsx")
    assert [s.text for s in layout.segments] == ["Отчёт", "Итого: <s2>сумма</s2>"]
    out = write_office_zip(
        data, {"sharedStrings#si0": "Report", "sharedStrings#si1": "Total: <s2>amount</s2>"}, filetype="xlsx"
    )
    assert [s.text for s in read_office_zip(out, filetype="xlsx").segments] == ["Report", "Total: <s2>amount</s2>"]
