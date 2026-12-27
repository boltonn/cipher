"""In-process OCR with Datalab's Indra OCR (`indra-ocr`): CPU-only ONNX models, no server, no HTTP.

Each page is rendered and read inside a pool of worker processes, one single-threaded Indra
converter per process -- Indra's own scaling recipe (`indra_ocr.convert_many`). Its markdown
(tables as HTML) goes through `parse_page`; where each text block and line sits is in `OcrPage.blocks`.

Weights come from `INDRA_OCR_MODEL_DIR`, else the Hugging Face cache (downloaded on first use).
"""

import asyncio
import ctypes
import multiprocessing
import signal
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

from cipher.schemas.content.layout import PageBlock
from pyocr.pages import pages_to_read, render_pages
from pyocr.parse import parse_page
from pyocr.schemas import OcrRequest, OcrResponse

INDRA_MODEL = "datalab-to/indra-ocr"
# Indra reads PDFs at 200 dpi: about 2200 px on the long side of a Letter / A4 page.
INDRA_MAX_SIDE = 2200
_WORKER_GB = 0.7  # measured: about 0.6 per process
_SPARE_GB = 4.0

_converter = None
_PR_SET_PDEATHSIG = 1


def _die_with_parent() -> None:
    """Ask Linux to end this worker when the process that started it dies, so a crash leaves no orphans."""
    if sys.platform == "linux":
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(_PR_SET_PDEATHSIG, signal.SIGTERM)


def _free_gb() -> float | None:
    """Memory programs can still take without swapping; None where Linux's `/proc/meminfo` isn't there."""
    try:
        lines = Path("/proc/meminfo").read_text().splitlines()
    except OSError:
        return None
    return next((int(line.split()[1]) / 1024**2 for line in lines if line.startswith("MemAvailable:")), None)


def workers_that_fit(*, cores: int, free_gb: float | None) -> int:
    """One worker per core, or fewer when memory would run out (24 of them take about 15 GB)."""
    if free_gb is None:
        return cores
    return max(1, min(cores, int((free_gb - _SPARE_GB) / _WORKER_GB)))


def _start_worker(model_dir: Path | None) -> None:
    global _converter
    _die_with_parent()
    import cv2  # noqa: PLC0415
    import indra_ocr

    cv2.setNumThreads(1)
    _converter = indra_ocr.load(model_dir, threads=1, mode="ocr")


def _box(bbox: list[float], width: int, height: int, rotation: int = 0) -> dict[str, float]:
    """`bbox` (pixels on the page as read) normalized to the page as stored.

    Indra reads a sideways page turned `rotation` degrees clockwise, and its boxes are on that upright page
    (`width` x `height` are the stored page's); they are turned back so they land where the page is shown.
    """
    upright_width, upright_height = (height, width) if rotation % 180 else (width, height)
    x0, y0, x1, y1 = (
        min(max(value / side, 0.0), 1.0)
        for value, side in zip(bbox, (upright_width, upright_height, upright_width, upright_height), strict=True)
    )
    if rotation == 90:
        x0, y0, x1, y1 = y0, 1 - x1, y1, 1 - x0
    elif rotation == 180:
        x0, y0, x1, y1 = 1 - x1, 1 - y1, 1 - x0, 1 - y0
    elif rotation == 270:
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    return {"xmin": x0, "ymin": y0, "xmax": x1, "ymax": y1}


def _inside(line_box: list[float], block_box: list[float]) -> bool:
    cx, cy = (line_box[0] + line_box[2]) / 2, (line_box[1] + line_box[3]) / 2
    return block_box[0] <= cx <= block_box[2] and block_box[1] <= cy <= block_box[3]


def _inside_share(box: dict[str, float], outer: dict[str, float]) -> float:
    """Share of `box`'s area inside `outer` (normalized boxes)."""
    width = min(box["xmax"], outer["xmax"]) - max(box["xmin"], outer["xmin"])
    height = min(box["ymax"], outer["ymax"]) - max(box["ymin"], outer["ymin"])
    area = (box["xmax"] - box["xmin"]) * (box["ymax"] - box["ymin"])
    return max(width, 0) * max(height, 0) / area if area > 0 else 0.0


def _area(box: dict[str, float]) -> float:
    return (box["xmax"] - box["xmin"]) * (box["ymax"] - box["ymin"])


def _is_echo(
    block: dict, blocks: list[dict], *, max_chars: int, max_misread_chars: int, min_inside: float, min_height: float
) -> bool:
    """Whether `block` re-reads part of a bigger block it sits in (see `without_echoes`)."""
    text = block["text"].replace(" ", "")
    for other in blocks:
        if (
            other is block
            or _area(other["box"]) <= _area(block["box"])
            or _inside_share(block["box"], other["box"]) < min_inside
        ):
            continue
        if len(text) <= max_chars and block["text"].lower() in other["text"].lower():
            return True
        line_boxes = [line["box"] for line in other.get("lines") or []] or [other["box"]]
        height = block["box"]["ymax"] - block["box"]["ymin"]
        if (len(text) == 1 or (len(text) <= max_misread_chars and text.isalpha())) and any(
            _inside_share(block["box"], line) >= min_inside and height >= min_height * (line["ymax"] - line["ymin"])
            for line in line_boxes
        ):
            return True
    return False


def without_echoes(
    markdown: str,
    blocks: list[dict],
    *,
    max_chars: int = 3,
    max_misread_chars: int = 2,
    min_inside: float = 0.6,
    min_height: float = 0.6,
) -> tuple[str, list[dict]]:
    """Drop blocks that re-read a letter or two of a bigger block they sit in, and their text in the page.

    Indra often reads large lettering (logos, banners, signatures) twice: the word ("DERMATOLOGY"), then some
    of its letters again as blocks of their own inside it ("O", "M"), sometimes misread. A block is such an echo
    when at least `min_inside` of it lies inside a bigger block and either its text (at most `max_chars`
    characters) is in that block's text, or it is one character, or up to `max_misread_chars` letters ("lt" read as
    "It"), as tall as (`min_height`) the line it sits in -- not two digits, which can be a real number in a list. Short real text inside a bigger block ("X No" in a form row) has
    more characters and is kept. The kept blocks' own lines are cleaned the same way.
    """
    echo_of = partial(
        _is_echo, max_chars=max_chars, max_misread_chars=max_misread_chars, min_inside=min_inside, min_height=min_height
    )
    is_echo = [echo_of(block, blocks) for block in blocks]
    kept = [
        {**block, "lines": [line for line in block["lines"] if not echo_of(line, block["lines"])]}
        if block.get("lines")
        else block
        for block, echo in zip(blocks, is_echo, strict=True)
        if not echo
    ]
    lines = markdown.split("\n")
    for block, echo in zip(blocks, is_echo, strict=True):
        index = next((n for n, line in enumerate(lines) if line.strip() == block["text"]), None) if echo else None
        if index is not None:
            del lines[index]
    return "\n".join(lines), kept


def _read_page(path: str, page_number: int, max_side: int) -> tuple[str, list[dict]]:
    """Markdown of one page and its text blocks with their lines (boxes normalized), read in this worker.

    A page Indra turned to read has its boxes turned back onto the page as stored; a page set in vertical
    columns (read in a turned frame) is left without blocks.
    """
    _, image = next(render_pages(Path(path), pages=[page_number], max_side=max_side))
    assert _converter is not None, "worker not started (_start_worker)"
    page = _converter.ocr(np.asarray(image.convert("L")))
    markdown = page.markdown if page.markdown is not None else page.text
    width, height = image.size
    if page.vertical:
        return markdown, []
    blocks = []
    for block in page.blocks:
        text = (block.get("text") or "").strip()
        if not text or block["label"] == "Picture":
            continue
        lines = [
            {"text": line.text, "box": _box(line.box, width, height, page.rotation)}
            for line in page.lines
            if line.text.strip() and _inside(line.box, block["bbox"])
        ]
        blocks.append(
            {
                "page": page_number,
                "label": block["label"],
                "text": text,
                "box": _box(block["bbox"], width, height, page.rotation),
                "lines": lines,
            }
        )
    return without_echoes(markdown, blocks)


class IndraOcr:
    """Reads pages on this machine's CPU cores with Indra OCR."""

    def __init__(self, *, workers: int | None = None, model_dir: Path | None = None, max_side: int = INDRA_MAX_SIDE):
        try:
            import indra_ocr
        except ImportError as e:
            raise RuntimeError(
                "Indra OCR is not installed -- `uv sync --extra ocr` (cipher-orchestration) or `pip install pyocr[indra]`"
            ) from e
        self.model = INDRA_MODEL
        self.max_side = max_side
        self.model_dir = model_dir
        self.workers = workers or workers_that_fit(cores=indra_ocr.usable_cores(), free_gb=_free_gb())
        # spawn, not fork: the parent holds an event loop, DB connections and threads
        self._pool = ProcessPoolExecutor(
            max_workers=self.workers,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_start_worker,
            initargs=(model_dir,),
        )

    async def health(self) -> bool:
        """True once a worker has read the model, False when its files are missing."""
        import indra_ocr

        try:
            await asyncio.to_thread(indra_ocr.model_dir, self.model_dir)
        except indra_ocr.ModelError:
            return False
        await asyncio.get_running_loop().run_in_executor(self._pool, abs, 0)
        return True

    async def ocr(self, path: Path, request: OcrRequest) -> OcrResponse:
        """Transcribe the requested pages of a PDF or image."""
        total, pages = await asyncio.to_thread(pages_to_read, path, request.pages, request.scanned_only)
        numbers = [page for page in (range(1, total + 1) if pages is None else pages) if 1 <= page <= total]
        loop = asyncio.get_running_loop()
        results = await asyncio.gather(
            *(loop.run_in_executor(self._pool, _read_page, str(path), number, self.max_side) for number in numbers)
        )
        pages = []
        for number, (markdown, blocks) in zip(numbers, results, strict=True):
            page = parse_page(markdown, page_number=number)
            page.blocks = [PageBlock.model_validate(block) for block in blocks]
            pages.append(page)
        return OcrResponse(model=self.model, page_count=total, pages=pages)

    async def aclose(self) -> None:
        """Stop the worker processes."""
        await asyncio.to_thread(self._pool.shutdown, cancel_futures=True)
