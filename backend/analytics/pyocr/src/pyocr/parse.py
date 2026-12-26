"""Parse an OCR engine's page output into markdown and tables.

Tables arrive as HTML `<table>`; they become `ExtractedTableInfo` (cells + markdown) and are
swapped for pipe tables in the page markdown so chunks don't carry tag noise.
"""

import re
from html.parser import HTMLParser

from cipher.schemas.content.document import ExtractedTableInfo
from pyocr.schemas import OcrPage

# An image reference (`![image](placeholder)`) points at nothing we keep.
_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_TABLE_RE = re.compile(r"<table\b.*?</table>", re.DOTALL | re.IGNORECASE)
_EMPTY_OUTPUTS = frozenset({"", "null", "none"})


class _TableParser(HTMLParser):
    """HTML table -> row-major cells; colspan pads, rowspan carries the value down."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._carried: dict[int, tuple[str, int]] = {}
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th") and self.rows:
            attributes = dict(attrs)
            self._cell = []
            self._span = (int(attributes.get("colspan") or 1), int(attributes.get("rowspan") or 1))
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag not in ("td", "th") or self._cell is None:
            return
        row = self.rows[-1]
        self._fill_carried(row)
        text = " ".join("".join(self._cell).split())
        colspan, rowspan = self._span
        for offset in range(colspan):
            if rowspan > 1:
                self._carried[len(row)] = (text if offset == 0 else "", rowspan - 1)
            row.append(text if offset == 0 else "")
        self._cell = None

    def _fill_carried(self, row: list[str]):
        while len(row) in self._carried:
            text, remaining = self._carried.pop(len(row))
            if remaining > 1:
                self._carried[len(row)] = (text, remaining - 1)
            row.append(text)

    def cells(self) -> list[list[str]]:
        rows = [row for row in self.rows if any(row)]
        width = max((len(row) for row in rows), default=0)
        return [row + [""] * (width - len(row)) for row in rows]


def cells_to_markdown(cells: list[list[str]]) -> str:
    """Render row-major cells as a pipe table (first row is the header)."""
    header, *rows = [[c.replace("|", "\\|") for c in row] for row in cells]
    lines = [f"| {' | '.join(header)} |", f"| {' | '.join(['---'] * len(header))} |"]
    lines.extend(f"| {' | '.join(row)} |" for row in rows)
    return "\n".join(lines)


def _extract_tables(text: str, page_number: int) -> tuple[str, list[ExtractedTableInfo]]:
    tables = []

    def replace(match: re.Match) -> str:
        parser = _TableParser()
        parser.feed(match.group(0))
        cells = parser.cells()
        if not cells:
            return ""
        markdown = cells_to_markdown(cells)
        tables.append(ExtractedTableInfo(cells=cells, markdown=markdown, page_number=page_number))
        return f"\n\n{markdown}\n\n"

    return _TABLE_RE.sub(replace, text), tables


_RUNAWAY_MAX_PERIOD = 400
_RUNAWAY_MIN_REPEATS = 4
_RUNAWAY_MIN_CHARS = 200


def trim_runaway(text: str) -> tuple[str, bool]:
    """Cut a decoding loop off the end of `text`, keeping one copy of the repeated unit.

    A page that makes the model loop (an empty table header, a boilerplate line) runs
    to the token cap repeating itself -- sometimes text that isn't on the page at all.
    The loop shows as a tail that repeats with a fixed period.
    """
    for period in range(1, min(_RUNAWAY_MAX_PERIOD, len(text) // _RUNAWAY_MIN_REPEATS) + 1):
        span = max(period * _RUNAWAY_MIN_REPEATS, _RUNAWAY_MIN_CHARS)
        if span + period > len(text) or text[-span:] != text[-span - period : -period]:
            continue
        start = len(text) - span - period
        while start > 0 and text[start - 1] == text[start - 1 + period]:
            start -= 1
        return text[: start + period].rstrip(), True
    return text, False


def parse_page(raw: str, page_number: int) -> OcrPage:
    """Split one page's raw model output into clean markdown and tables."""
    text, is_truncated = trim_runaway(raw.strip())
    if text.lower() in _EMPTY_OUTPUTS:
        return OcrPage(page_number=page_number, markdown="")
    text, tables = _extract_tables(_IMAGE_REF_RE.sub("", text), page_number=page_number)
    markdown = re.sub(r"\n{3,}", "\n\n", text).strip()
    if markdown.lower() in _EMPTY_OUTPUTS:
        markdown = ""
    return OcrPage(page_number=page_number, markdown=markdown, tables=tables, is_truncated=is_truncated)
