# Translation

Non-English text is translated into English on demand (search hits, a file in the viewer) or ahead
of time (`cipher translate`), with the file's structure kept and every distinct passage translated
once. Unbuilt follow-ups: [proposals/translation.md](proposals/translation.md).

## How it runs

```
search hit / file / cipher translate
  → segments: the file's extracted text cut at paragraph breaks (or, for a download, the file's own blocks)
  → language per segment (fastText lid.176); English is left alone
  → translation table, by sha256(target : normalized text)  ── hit → done
  → miss → pyprompt `translate` pack → Gemma 4 E4B on pyvllm `translate` (:8012, GPU 0)
           URLs / addresses / codes swapped for <xN/> placeholders (pyselectors.protected_spans)
           checks: placeholders, <sN> formatting tags, table rows, length, output language
  → stored, shared by every file and dataset with the same text
```

The API never loads a model; the only GPU work is the call to the `translate` server. It has to
be running for on-request translation (`pyvllm up translate`); otherwise the API answers 503 with
that command. `cipher translate` starts it for the run. It needs most of GPU 0, so it and the
`ocr` model take turns.

Translation can instead go to any OpenAI-compatible API, separate from the chat and agent model
(`LLM__*`): set every field of the pack's model, e.g.

```
PACK_LLMS__TRANSLATE__PROVIDER=openai
PACK_LLMS__TRANSLATE__MODEL=<model id>
PACK_LLMS__TRANSLATE__API_KEY=<key>
PACK_LLMS__TRANSLATE__BASE_URL=https://<host>/v1
```

Then nothing is started locally, vLLM-only request options are left out, and a 503 names the
endpoint (or says the key was refused). The cache key has no model in it: passages translated
before keep their English when the model changes.

| Piece | Where |
|---|---|
| Language per chunk | `cipher detect-language` → `chunk.language` (`cipher.orchestration.language`, fastText lid.176 or lingua, CPU) |
| Model server | `analytics/pyvllm` `translate` spec |
| Prompt, placeholders, checks | `analytics/pyprompt`: `translate` pack, `PromptRunner.translate`, `pyprompt.translation`; packs name their model in `PACK_LLMS__<HANDLE>__*` |
| Protected spans | `analytics/pyselectors`: `protected_spans` (selectors, URLs, hashes, letter-digit codes) |
| File structure in and out | `analytics/pyparse` `layout`: Word paragraphs, table cells, headers, PowerPoint paragraphs and notes, Excel shared strings, with formatting as `<sN>` tags (`layout.runs`), rewritten in place; PDF text blocks with page + box, English laid over the original page; OCR'd pages and images from the blocks OCR stored (`layout.image`: `blocks_to_segments`, `write_image_overlay`) |
| Cache | `translation` table (migration 0074), `PostgresTranslationRepository` |
| Glue | `cipher.orchestration.translate` (`translate_chunks`, `file_segments`, `translated_document`, `translate_workflow`) |
| API | `routes/translations.py` |
| UI | `features/translation`; search hits' Original / English switch; the viewer's Preview / Text and Original / English switches (`translated-file-preview`) |

## API

| Route | |
|---|---|
| `POST /chunks/translate` `{chunkIds}` | Search hits: each hit's paragraphs, whole, in English (`textTranslated`, `segments`). Out-of-scope chunks are left out. |
| `GET /files/{id}/translation` | The file's text with stored translations only; `missingCount` = segments still to translate. |
| `POST /files/{id}/translation` | Translate what's missing, then the same. |
| `POST /files/{id}/translation/email` | An HTML email's rendered body in English, block by block, text loose beside a nested block included (`pyparse.layout.html`: links, images, styles and line breaks kept; a mostly-English block is left as it is, like everywhere); `html` is null for a plain-text email. |
| `GET /files/{id}/translation/download` | The file itself in English: Word, PowerPoint (slides + notes) and Excel (text cells) rewritten in place, PDF with an English layer. `page=N`: that PDF page alone, translated and built on its own (the viewer). 422 for other formats or a page past the end. |
| `GET /files/{id}/translation/page?offset=` | `{page, pageCount}`: the PDF page holding the text at `offset` (a search hit), where the English view opens. Exact from page spans where extraction kept them (OCR'd files), else the page whose text layer shares most words with the passage's first 300 characters (pdfium, ~0.2 s for 150 pages). 422 for non-PDFs and PDFs pdfium can't open. |
| `GET /datasets/{id}/translations/review` | Uncorrected translations with `issues` from that dataset, the passages most chunks hold first (then most issues), with their source text and `chunkCount`. |
| `PUT /translations/{id}` `{textTranslated}` | An analyst's correction (or the same text: accepted as right); applies everywhere the passage appears, keeps the model's text as `textMachine`. Needs read access to a dataset the text was translated for. |

## Storage

`translation`: `id` (`sha256("en:" + normalized text)`), `source_language`, `target_language`,
`text_source`, `dataset_ids` (datasets the text was translated for; migration 0076), `text_translated`, `text_machine` (set on correction), `model`, `issues`, `is_corrected`,
`corrected_by`, `date_created`, `date_corrected`. Shared across datasets: lookups start from text the
caller can already read, and the review list goes through `dataset_ids`. The `translation` table is the
source of truth; each chunk keeps a **copy** of its paragraphs' English in `chunk.text_translated` with the
ids it was built from in `chunk.translation_ids` (migration 0082), so keyword search matches the original
or the English: an English query finds Russian and Farsi files by their English. It is written when hits
are translated and by `cipher translate`, rewritten for every chunk holding a passage when that passage is
corrected, and cleared when a re-embed changes the chunk's text. Postgres: a second field in the pg_search
BM25 index (rebuilt at API start) or part of `text_tsv`; Elasticsearch: a `text_translated` field
(`cipher sync-search --index chunks --rebuild` once, after the mapping change). A translated **file** (`/translation/download`) is kept once built, at `TRANSLATION_CACHE_URI`
(a folder or `s3://` prefix; default `~/.cache/cipher/translations`) under a key made of the source bytes and
the English of every block: rebuilding never calls the model, and a correction changes the key, so the next
open builds it again.

Where OCR'd text sits: `extracted_text.layout` (migration 0081), the blocks Indra OCR read (`PageBlock`:
page, label, text, box normalized to the page, lines with boxes, offsets into `content`). Pages with a text
layer get their blocks from the PDF itself when the file is built. Older OCR results (jina-ocr) have no positions, so pages
it read have no English layer. Re-runs (`cipher translate`, a new model) never overwrite a corrected row.

`issues` are checks still failed after one retry: `formatting_lost` (tags or table rows), `too_short`
/ `too_long` (length ratio outside 0.45–2.6 for 80+ characters), `identifier_changed` (a placeholder
missing), `wrong_language` (40+ letters detected as another language). The viewer marks them.

## UI

Search hits show their language; the results bar switches all non-English hits to English
(remembered per browser), marking each translated hit with a small amber language code. Queries are
not translated: semantic search already matches across languages. A hit labelled English can hold a
paragraph in another language (a French notice under an English email); with results in English it
is translated too, but only when it reads as prose in that language (its common small words:
`language.reads_as_prose`), so name lists, tables and code that score as French or Dutch are
left alone. The viewer has two switches: **Preview | Text** (the file as it looks, or its words with
search marks and entities) and, for a hit not in English, **Original | English** (shared with the results
list). Preview + English is the file itself in English: an email as sent, a PDF / Word / PowerPoint /
Excel file or an image (diagram, scan) with its text replaced in place -- diagram labels one by one, each
in its own box. A PDF is shown a page at a time: it opens on the hit's page, only that page is
translated (~2 s rather than a minute for a 146-page report), the next page is prepared in the background,
and Download builds every page. `cipher translate --all-pages` translates every page ahead of time
instead, for a small dataset or idle GPUs. Text + English is the file's text with translated passages marked in amber; clicking one
shows the original and lets an analyst correct it. Formats with no English version of their own, and
images read by the retired jina-ocr, fall back to Text + English with a note. A diagram's short labels are translated
together as one numbered list (a label per number) so the model sees the whole diagram and reads a label
wrapped over two lines as one phrase ("Plan for / development"); the English is matched back by number,
and a phrase the model repeats on both halves is kept on the first. **Text regions** (the View of any
OCR'd file -- its page, every preview -- and the search preview's Preview + Original) outlines the blocks OCR read; clicking one shows its text, and admins can correct
it in place (the same reviewed OCR text correction, which also moves every block's offsets) or **Adjust
box**: drag to move, corners to resize, saved on every copy of the content with the block's lines moved
along (`PUT /files/{id}/text/blocks/{index}` `{box}`); the English file is rebuilt in the new place. The
block's label menu relabels it with one of the OCR engine's block types (`{label}`, `PAGE_BLOCK_LABELS`:
text, section header, table …; its text stays as read). A block OCR left out of the file's text (no offsets: page
headers and footers, a table read differently) has its own text corrected instead (`{text}`); the file's text is
unchanged. Blocks are matched to the text across table pipes and rules, so most tables are corrected in place.
Clicking a block shows its text with the names found in it highlighted; for an admin its box can be dragged or
resized on the page right away and **Edit text** opens its text, and one **Save** stores both (a change to the
file's text is reviewed first, like any correction).
**Not text** removes a block OCR read where there is no text, box and text together
(`DELETE /files/{id}/text/blocks/{index}`); removing the last of the text leaves the file with none (its
search chunks deleted) and labels its content not `has_text` as the analyst. **Draw box** lets an admin drag around text OCR missed and
type it (`POST /files/{id}/text/blocks` `{page, box, text}`): it joins the text after the last block
above it on the page (top to bottom, then left to right). It works on any image even when OCR found no text or hasn't run (the
toggle shows on every image for admins): the first box becomes the file's text, on every copy of its bytes,
stored as that page's OCR text and marked corrected (so an OCR run keeps it), `has_text` labelled, and the steps
that read text queued. **Merge** joins blocks OCR read in pieces (a logo's
words) into one box: pick the others on the page, then confirm (`POST /files/{id}/text/blocks/merge`
`{indexes}`); only the layout changes, the text stays as it is. Not text and Draw box are saved as a reviewed text correction
(`dryRun`, `rerun`, 409 while a step reading the text runs); saving redoes every step that already read the
text (search at once, the rest on the next pipeline run). Any box or label change flags the text corrected, so
an OCR re-run leaves it alone; a correction that fills a text that had none labels it `has_text`. On the dataset page the Translation row links
"N to review": translations that failed a check, to fix or mark as right. Machine translation is AI output, so it is amber with a
"Machine translation from …" label.

## PDFs with right-to-left text

Some PDF writers (Chrome's print to PDF among them) store Arabic-script and Hebrew letters in visual
order, so the text layer reads words backwards; others map each lam-alef ligature (لا) to alef-lam, so
`العلاجية` reads `العالجية` and keyword search misses every such word (InDesign, LibreOffice; all three
Saudi Ministry of Health reports in the eval kit); others embed a font with no character map, so the text
layer is glyph codes (`!! # $ %`). `cipher ocr` sends such pages to OCR along with scans
(`pyocr.pages.unreadable_pages` compares the text order with the glyph positions, flags an alef-lam whose
two letters share one glyph box, and flags a page whose text is under half letters and digits: real
pages, tables included, measure 0.6 and up, garbled ones 0.2-0.4). Words stored in visual order along a
line are not a fault: text extraction puts them back in reading order, and so does the English PDF
(pdfplumber reads letters by position, so each Arabic-script or Hebrew line goes through the Unicode bidi
algorithm). With Indra OCR
(the default) the translated file gets English on those pages from the blocks it stored.

## Measured (2× RTX 3090, 2026-11-30 / 12-06)

| | |
|---|---|
| Gemma 4 E4B throughput | ~5.6k–8k source chars/s on one GPU at 64 in flight |
| `translation-eval` dataset (23 non-English files, 218k chars) | 32 s including model client start-up |
| 20 search hits, cached | 0.8 s; uncached ~3–4 s |
| Word document, 626 paragraphs (cached) | 7.7 s to rebuild |
| `detect-language` over `rag` (75k chunks) | 2 min, CPU (database-bound; the model itself ~15× faster per core than lingua) |
| Language detection, 4,069 real chunks (gold: 5-of-6 detector agreement, Gemma 4 for the rest) | fastText: 1.6% of foreign chunks missed, 0.15% of English/textless chunks called another language; lingua: 0.9% / 4.8% (Tagalog, Latin, Catalan on lists, addresses, code) |
| Language detection, short text (public 20-language set, first 4 / 8 words right) | fastText 85% / 95%, lingua 81% / 95%; fastText leaves Swahili unknown |
| Gemma 4 as a page reader vs jina-ocr | 0.99 vs 1.85 pages/s, CER 8.2% vs 1.6%, dropped most of one page: OCR stayed on jina-ocr (since replaced by Indra) |

Models tried and rejected (NLLB, HY-MT, TranslateGemma) and the corpus are in the eval kit,
`~/data/cipher/translation-eval/`.
