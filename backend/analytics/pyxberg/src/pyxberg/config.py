"""xberg (kreuzberg) extraction configs."""

from kreuzberg import ExtractionConfig, OcrConfig, PageConfig


def extraction_config(
    *, disable_ocr: bool = False, ocr: OcrConfig | None = None, pages: PageConfig | None = None
) -> ExtractionConfig:
    """An `ExtractionConfig`, with OCR switched off when `disable_ocr`.

    `disable_ocr` is the only thing that stops OCR (`ocr=None` still runs the default engine), but
    kreuzberg's type stub leaves it out of `ExtractionConfig.__init__` (4.9.9 through 4.10.4), so it is
    set on the built config, which the binding accepts.
    """
    config = ExtractionConfig(ocr=ocr, pages=pages)
    setattr(config, "disable_ocr", disable_ocr)  # noqa: B010 -- missing from kreuzberg's stub, see above
    return config
