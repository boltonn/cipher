"""What pdfium says about a PDF: whether it needs a password, and how many pages it has (the `pdf` extra)."""

import threading
from functools import cache
from typing import BinaryIO

from loguru import logger

_PDFIUM_LOCK = threading.Lock()  # pdfium is not thread-safe, and files are typed in several threads at once


def needs_password(raw: BinaryIO) -> bool:
    """True when a PDF marked `/Encrypt` can't be opened without a password (every one, without pypdfium2)."""
    try:
        import pypdfium2  # noqa: PLC0415
    except ImportError:
        _warn_no_pdfium()
        return True
    raw.seek(0)
    try:
        with _PDFIUM_LOCK:
            pypdfium2.PdfDocument(raw).close()
    except pypdfium2.PdfiumError as e:
        return getattr(e, "err_code", None) == pypdfium2.raw.FPDF_ERR_PASSWORD
    return False


def page_count(raw: BinaryIO) -> int | None:
    """A PDF's pages: 0 when it can't be opened (damaged, needs a password), None without pypdfium2."""
    try:
        import pypdfium2  # noqa: PLC0415
    except ImportError:
        return None
    raw.seek(0)
    try:
        with _PDFIUM_LOCK:
            document = pypdfium2.PdfDocument(raw)
            try:
                return len(document)
            finally:
                document.close()
    except pypdfium2.PdfiumError:
        return 0


@cache
def _warn_no_pdfium() -> None:
    logger.warning(
        "Missing pypdfium2 (install filetyper's `pdf` extra): without it filetyper can't tell a PDF that needs "
        "a password from one only locked against editing or printing, so every PDF with /Encrypt is flagged "
        "is_encrypted, including ones that open freely"
    )
