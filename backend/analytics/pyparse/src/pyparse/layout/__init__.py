"""Read a file as anchored text segments and write changed text back in place (translation, redaction).

Formats: `docx`, `pptx` and `xlsx` (rewritten in place); `pdf` (an English layer over the original pages:
text-layer blocks read here, OCR'd pages from the blocks OCR stored); images (English drawn over the
blocks OCR found, `write_image_overlay`); an email's `html` body is rewritten block by block (`read_html`).
"""

from pyparse.layout.docx import read_docx, write_docx
from pyparse.layout.html import read_html, write_html
from pyparse.layout.image import blocks_to_segments, write_image_overlay
from pyparse.layout.office_zip import read_office_zip, write_office_zip
from pyparse.layout.pdf import pdf_page_count, pdf_page_texts, read_pdf, write_pdf_overlay

LAYOUT_FILETYPES = frozenset({"docx", "pdf", "pptx", "xlsx"})
# Images rewritten from their OCR blocks; written back in the same format.
IMAGE_FILETYPES = frozenset({"bmp", "gif", "jpeg", "png", "tiff", "webp"})

__all__ = [
    "IMAGE_FILETYPES",
    "LAYOUT_FILETYPES",
    "blocks_to_segments",
    "pdf_page_count",
    "pdf_page_texts",
    "read_docx",
    "read_html",
    "read_office_zip",
    "read_pdf",
    "write_docx",
    "write_html",
    "write_image_overlay",
    "write_office_zip",
    "write_pdf_overlay",
]
