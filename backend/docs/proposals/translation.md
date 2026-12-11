# Translation: still to build

What [docs/translation.md](../translation.md) doesn't do yet, in rough priority order. The eval kit
(`~/data/cipher/translation-eval/`: Russian/Farsi PDFs, DOCX, a Russian mailing list, nine
diagrams, per-model outputs and scripts) is the test bed for each.

Built since: OCR re-reads PDF pages whose right-to-left text is stored backwards, whose lam-alef
ligatures read alef-lam, or whose text layer is glyph codes (`pyocr.pages.unreadable_pages`), nested PDF blocks are folded, the review list (dataset
page, Translation row, "N to review", most repeated passages first), PowerPoint/Excel downloads, rendered
emails in English (including text loose beside nested blocks), and -- with Indra OCR as the default
engine keeping each block's box (`extracted_text.layout`) -- English drawn in place on OCR'd PDF pages and
images (diagrams), shown in the viewer (Preview + English) and cached once built; each chunk's English
kept on the chunk so keyword search matches it; diagram labels translated together as a numbered list
(wrapped labels read as one phrase); OCR blocks shown in the viewer, their text corrected and their boxes
moved or resized in place. Real public PDFs are in the eval kit (`rtl-real/`: two Farsi government
documents stored backwards, a Farsi journal article with a garbled text layer, a French UN report; `rtl-real-ar/`: three Saudi
Ministry of Health reports whose لا ligatures read ال).

1. **Add a block OCR missed.** On the Boeing diagram Indra never reads one label (at 1x, 2x or 3x
   scale), so it can't be translated; an analyst could draw a box and type its text.

Measured and dropped: re-reading small text at twice the resolution (cropping a block from a 4,400 px
render) gave the same text or worse on the NSW Farsi poster, and upscaling the Boeing diagram found no
new labels, so nothing was built.
