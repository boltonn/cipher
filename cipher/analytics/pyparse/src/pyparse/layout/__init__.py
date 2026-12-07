"""Read a file as anchored text segments and write changed text back in place (translation, redaction).

Formats: `docx`, `pptx` and `xlsx` (rewritten in place) and `pdf` with a text layer (an English layer
over the original pages); an email's `html` body is rewritten block by block (`read_html`). Others read their text through extraction and are shown, not rewritten.
"""

from pyparse.layout.docx import read_docx, write_docx
from pyparse.layout.html import read_html, write_html
from pyparse.layout.office_zip import read_office_zip, write_office_zip
from pyparse.layout.pdf import read_pdf, write_pdf_overlay

LAYOUT_FILETYPES = frozenset({"docx", "pdf", "pptx", "xlsx"})

__all__ = [
    "LAYOUT_FILETYPES",
    "read_docx",
    "read_html",
    "read_office_zip",
    "read_pdf",
    "write_docx",
    "write_html",
    "write_office_zip",
    "write_pdf_overlay",
]
