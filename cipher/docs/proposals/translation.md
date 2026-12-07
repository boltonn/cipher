# Translation: still to build

What [docs/translation.md](../translation.md) doesn't do yet, in rough priority order. The eval kit
(`~/data/cipher/translation-eval/`: Russian/Farsi PDFs, DOCX, a Russian mailing list, nine
diagrams, per-model outputs and scripts) is the test bed for each.

Built since: OCR re-reads PDF pages whose right-to-left text is stored backwards (`pyocr.pages.unreadable_pages`),
nested PDF blocks are folded, the review list (dataset page, Translation row, "N to review"), PowerPoint/Excel downloads, keyword search across languages, and rendered emails in English
(including text loose beside nested blocks).

1. **Diagrams in place.** Images already get an English view through their OCR text. Laying English
   over the image needs line boxes: take geometry from a line detector and text from Gemma 4
   (`scripts/hybrid_diagram.py`). Pick the detector first: PaddleOCR PP-OCRv5, Surya, or docling layout.
2. **OCR'd PDF pages in the download.** Pages read by OCR (scans, backwards RTL) get no English layer;
   the text layer's glyph boxes could still give geometry for broken RTL pages.
3. **Viewer overlay**: positioned English over the PDF page in the browser instead of a download only.
4. **Review order by repetition.** The review list sorts by issue count; counting how often a passage
   appears would put the most valuable corrections first.
