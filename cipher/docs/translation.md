# Translation

Non-English text is translated into English on demand (search hits, a file in the viewer) or ahead
of time (`cipher translate`), with the file's structure kept and every distinct passage translated
once. Unbuilt follow-ups: [proposals/translation.md](proposals/translation.md).

## How it runs

```
search hit / file / cipher translate
  → segments: the file's extracted text cut at paragraph breaks (or, for a download, the file's own blocks)
  → language per segment (lingua); English is left alone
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

| Piece | Where |
|---|---|
| Language per chunk | `cipher detect-language` → `chunk.language` (`cipher.orchestration.language`, lingua, CPU) |
| Model server | `analytics/pyvllm` `translate` spec |
| Prompt, placeholders, checks | `analytics/pyprompt`: `translate` pack, `PromptRunner.translate`, `pyprompt.translation`; packs name their model in `PACK_LLMS__<HANDLE>__*` |
| Protected spans | `analytics/pyselectors`: `protected_spans` (selectors, URLs, hashes, letter-digit codes) |
| File structure in and out | `analytics/pyparse` `layout`: Word paragraphs, table cells, headers, PowerPoint paragraphs and notes, Excel shared strings, with formatting as `<sN>` tags (`layout.runs`), rewritten in place; PDF text blocks with page + box, English laid over the original page |
| Cache | `translation` table (migration 0074), `PostgresTranslationRepository` |
| Glue | `cipher.orchestration.translate` (`translate_chunks`, `file_segments`, `translated_document`, `translate_workflow`) |
| API | `routes/translations.py` |
| UI | `features/translation`; search hits' Original / English switch; the viewer's English tab |

## API

| Route | |
|---|---|
| `POST /chunks/translate` `{chunkIds}` | Search hits: each hit's paragraphs, whole, in English (`textTranslated`, `segments`). Out-of-scope chunks are left out. |
| `GET /files/{id}/translation` | The file's text with stored translations only; `missingCount` = segments still to translate. |
| `POST /files/{id}/translation` | Translate what's missing, then the same. |
| `POST /files/{id}/translation/email` | An HTML email's rendered body in English, block by block, text loose beside a nested block included (`pyparse.layout.html`: links, images, styles and line breaks kept; a mostly-English block is left as it is, like everywhere); `html` is null for a plain-text email. |
| `GET /files/{id}/translation/download` | The file itself in English: Word, PowerPoint (slides + notes) and Excel (text cells) rewritten in place, PDF with an English layer. 422 for other formats. |
| `POST /search/query-translations` `{query, datasetIds}` | The query in the datasets' most common other languages (up to 3; a language with under 10% of the top one's files is skipped as a likely misdetection). Pass them as a search's `queryVariants`: a keyword match on any of them counts. |
| `GET /datasets/{id}/translations/review` | Uncorrected translations with `issues` from that dataset, most issues first, with their source text. |
| `PUT /translations/{id}` `{textTranslated}` | An analyst's correction (or the same text: accepted as right); applies everywhere the passage appears, keeps the model's text as `textMachine`. Needs read access to a dataset the text was translated for. |

## Storage

`translation`: `id` (`sha256("en:" + normalized text)`), `source_language`, `target_language`,
`text_source`, `dataset_ids` (datasets the text was translated for; migration 0076), `text_translated`, `text_machine` (set on correction), `model`, `issues`, `is_corrected`,
`corrected_by`, `date_created`, `date_corrected`. Shared across datasets: lookups start from text the
caller can already read, and the review list goes through `dataset_ids`. A translated chunk or file is never stored; it is rebuilt from
its segments. Re-runs (`cipher translate`, a new model) never overwrite a corrected row.

`issues` are checks still failed after one retry: `formatting_lost` (tags or table rows), `too_short`
/ `too_long` (length ratio outside 0.45–2.6 for 80+ characters), `identifier_changed` (a placeholder
missing), `wrong_language` (40+ letters detected as another language). The viewer marks them.

## UI

Search hits show their language; the results bar switches all non-English hits to English
(remembered per browser). **All languages** in the search bar (shown when the datasets hold other
languages) translates the query first and keyword-searches those words too, listing them in amber
under the bar; semantic search needs no translation, it already matches across languages. The viewer's **English** tab shows an HTML email as sent with its text in English (Rendered), or,
like every other file, the file's text with translated
passages marked in amber; clicking one shows the original and lets an analyst correct it. Word,
PowerPoint, Excel and PDF files offer the translated file itself. On the dataset page the Translation row links
"N to review": translations that failed a check, to fix or mark as right. Machine translation is AI output, so it is amber with a
"Machine translation from …" label.

## PDFs with right-to-left text

Some PDF writers (Chrome's print to PDF among them) store Arabic-script and Hebrew letters in visual
order, so the text layer reads words backwards. `cipher ocr` sends such pages to OCR along with scans
(`pyocr.pages.unreadable_pages` compares the text order with the glyph positions); a downloaded
translation leaves OCR'd pages as they were.

## Measured (2× RTX 3090, 2026-11-30 / 12-06)

| | |
|---|---|
| Gemma 4 E4B throughput | ~5.6k–8k source chars/s on one GPU at 64 in flight |
| `translation-eval` dataset (23 non-English files, 218k chars) | 32 s including model client start-up |
| 20 search hits, cached | 0.8 s; uncached ~3–4 s |
| Word document, 626 paragraphs (cached) | 7.7 s to rebuild |
| `detect-language` over `rag` (75k chunks) | 2 min, CPU |
| Gemma 4 as a page reader vs jina-ocr | 0.99 vs 1.85 pages/s, CER 8.2% vs 1.6%, dropped most of one page: OCR stays on jina-ocr |

Models tried and rejected (NLLB, HY-MT, TranslateGemma) and the corpus are in the eval kit,
`~/data/cipher/translation-eval/`.
