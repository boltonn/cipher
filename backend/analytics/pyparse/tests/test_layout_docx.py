from io import BytesIO

import pytest

docx = pytest.importorskip("docx")

from pyparse.layout import read_docx, write_docx  # noqa: E402


def _document() -> bytes:
    document = docx.Document()
    paragraph = document.add_paragraph("Модель ")
    paragraph.add_run("фон Неймана").bold = True
    paragraph.add_run(" описана в 1945 году.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Уровень"
    table.rows[0].cells[1].text = "Функции"
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def test_formatting_travels_as_tags_and_comes_back():
    data = _document()
    layout = read_docx(data)
    assert [s.text for s in layout.segments] == [
        "Модель <s2>фон Неймана</s2> описана в 1945 году.",
        "Уровень",
        "Функции",
    ]
    replaced = write_docx(
        data,
        {
            layout.segments[0].id: "The <s2>von Neumann</s2> model was described in 1945.",
            layout.segments[1].id: "Layer",
            layout.segments[2].id: "Functions",
        },
    )
    document = docx.Document(BytesIO(replaced))
    runs = document.paragraphs[0].runs
    assert "".join(run.text for run in runs) == "The von Neumann model was described in 1945."
    assert [run.text for run in runs if run.bold] == ["von Neumann"]
    assert [cell.text for cell in document.tables[0].rows[0].cells] == ["Layer", "Functions"]
