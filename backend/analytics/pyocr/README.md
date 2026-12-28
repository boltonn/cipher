# pyocr

Page OCR for PDFs and images with Indra OCR (Datalab; weights: modified OpenRAIL-M): a small ONNX line recogniser
run in this process on CPU by a worker pool, no server (~5.5 pages/s with 8 workers). `pyocr.indra.IndraOcr` has
`model`, `health`, `ocr(path, OcrRequest) -> OcrResponse` and `aclose`; `cipher ocr` runs it over a dataset.

`pages` picks the image-based PDF pages (text layer under 20 word characters) and renders pages (pdfium /
Pillow + pillow-heif); `parse` turns page markdown into text and tables (`ExtractedTableInfo`), and cuts decoding
loops (`OcrPage.is_truncated`).

Indra often reads large lettering twice (logos, banners, signatures; most often in 300-1,000 px images, not
the smallest): the word, then some of its letters again as blocks of their own inside it ("DERMATOLOGY", then
"O" and "M"), sometimes misread. `without_echoes` drops a block lying mostly (60%) inside a bigger block when
its text (at most 3 characters) is in that block's text, or when it is one character, or two letters ("lt" read
as "It"), as tall as the line it sits in; its line goes from the page text too, and a block's own lines are
cleaned the same way. Several-character text inside a bigger block ("X No" in a form row) and two-digit numbers
are kept. Checked by eye on rag (42 + 30 drawn cases); rag's stored OCR was cleaned to match on 2026-12-21
(290 blocks, ~1,130 lines, no names lost).

## Setup

```bash
uv sync --extra indra        # or cipher-orchestration's `ocr` extra, which includes it
cipher download-models --only indra-ocr   # into MODEL_DIR; or set INDRA_OCR_MODEL_DIR
```
