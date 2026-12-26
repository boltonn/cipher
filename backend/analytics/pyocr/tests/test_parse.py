from pyocr.parse import parse_page

TABLE_OUTPUT = """## Release History:

<table>
<thead>
  <tr><th>v4.2.0</th><th>1. First release.</th></tr>
  <tr><th>v4.3.2</th><th>1. To fix p2p issues<br>2. To improve throughput</th></tr>
</thead>
</table>

Done."""


def test_html_table_becomes_extracted_table_and_pipe_markdown():
    page = parse_page(TABLE_OUTPUT, page_number=2)
    assert page.tables[0].cells == [
        ["v4.2.0", "1. First release."],
        ["v4.3.2", "1. To fix p2p issues 2. To improve throughput"],
    ]
    assert page.tables[0].page_number == 2
    assert "<table" not in page.markdown
    assert "| v4.2.0 | 1. First release. |" in page.markdown
    assert page.markdown.endswith("Done.")


def test_spans_are_expanded():
    page = parse_page(
        '<table><tr><td colspan="2">A</td></tr><tr><td rowspan="2">B</td><td>1</td></tr><tr><td>2</td></tr></table>',
        page_number=1,
    )
    assert page.tables[0].cells == [["A", ""], ["B", "1"], ["B", "2"]]


def test_null_output_is_empty_page():
    assert parse_page("null", page_number=3).markdown == ""
    assert parse_page("  ", page_number=3).markdown == ""


def test_runaway_repetition_is_trimmed():
    """A decoding loop is cut back to one copy of the repeated unit and the page is flagged."""
    page = parse_page(
        "# Invoice\n\nTotal due: 40 USD\n\n" + "**USD CURRENCY: 1 USD = 1.0000 USD**\n\n" * 60 + "**USD CUR", 1
    )
    assert page.is_truncated
    assert page.markdown.count("USD CURRENCY") == 1
    assert page.markdown.startswith("# Invoice\n\nTotal due: 40 USD")


def test_ordinary_page_is_not_trimmed():
    """Short natural repetition (a list, a signature block) is left alone."""
    page = parse_page("Yes.\n\nYes.\n\nYes.\n\n- item\n- item\n- item", 1)
    assert not page.is_truncated
    assert page.markdown.count("Yes.") == 3


def test_image_reference_is_dropped():
    assert parse_page("Before\n\n![image](image_placeholder)\n\nAfter", page_number=1).markdown == "Before\n\nAfter"
