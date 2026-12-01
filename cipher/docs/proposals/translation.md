# Translation

Design + measurements for translating files (emails, PDFs, Office documents, images, plain text)
into English **with their structure intact**, at the scale of tens of thousands of files in hours,
plus fast translation of search results as they arrive.

Status: plan, not built. Everything under "Measured" was run on this machine (2× RTX 3090) on
2026-11-30; the eval corpus, scripts and outputs live in `~/data/cipher/translation-eval/`.

## 1. Recommendation in one screen

- **Translate lazily, cache permanently.** Search does not need English copies of everything: chunk
  embeddings are already cross-lingual (jina CLIR), so an English question finds Russian and Farsi
  chunks today. Translate (a) the chunks on a results page as they render, (b) a whole file when a
  user opens it and asks, and (c) whole datasets only when someone asks for that in bulk (`cipher translate`).
- **The unit of work is the segment**: one block-level piece of text (a PDF text block, a DOCX
  paragraph or table cell, an email paragraph or HTML text node, a diagram label) together with its
  **anchor** (where it sits: page + bbox, OOXML path, DOM path). Segments are keyed by a hash of
  their normalized text, so a segment is translated once **across every file and dataset**.
  43% of email paragraphs in `rag` are repeats (quoted replies, signatures, disclaimers).
- **Structure comes from writing translated segments back to their anchors**, one writer per
  format, never from asking a model to output a whole document. Inline formatting rides along as
  `<sN>…</sN>` tags that are validated after every call.
- **One model: Gemma 4 E4B** (Apache-2.0, decided 2026-11-30), served by pyvllm as `translate`.
  It handles plain segments (5,567 chars/s on one 3090), tagged segments (99/113 tags kept) and
  diagrams/images. Segments that fail the checks retry on the existing `llm` (Qwen3.8-27B), which is
  too slow for bulk (900 chars/s).
- **Language ID first.** `chunk.language` is NULL on all 76k chunks today, so nothing knows which
  text needs translating. Per-block fastText LID (`~/models/lid218e.bin` is already on disk) is cheap and unblocks everything else.
- **No new analytic.** Format work goes in **pyparse** (read a file into anchored segments, write
  replacements back), the model call in **pyprompt** (a `translate` prompt pack), protected spans in
  **pyselectors**, line boxes in **pyocr**, and the cache plus glue in orchestration (§2).

## 2. How it runs and where the code lives

The backend never loads a model. Splitting a file into segments and writing it back is plain
CPU Python that runs in-process; the only GPU work is an HTTP call to the `translate` model.

| Piece | Lives in | What it does |
|---|---|---|
| Model server | `analytics/pyvllm/models.py`: new `translate` spec (Gemma 4 E4B, port 8012) | `pyvllm up translate`, or started automatically by `cipher translate` the way `cipher ocr` starts `ocr` |
| Structure (read + write back) | **`analytics/pyparse`**, new `layout` module + `docx`/`pdf` extras | `read_layout(path) → DocumentLayout` (segments + anchors, inline styles as `<sN>` tags) and `write_layout(path, replacements, out)`. Email HTML already lives here. Not translation-specific: the same layout serves redaction and highlighting mentions inside the original file |
| Image line boxes | `analytics/pyocr` | a line-box mode next to page markdown, for scanned pages and diagrams |
| Model call | **`analytics/pyprompt`**, new `translate` pack + `PromptRunner.translate(...)` | Gemma-4 prompt with tag rules, image input for diagrams, and the per-segment checks (tags, length ratio, output language). Packs gain an optional model handle, so `translate` goes to Gemma 4 while the other packs stay on `llm` |
| Protected spans | `analytics/pyselectors` | URLs, emails, phones and hashes swapped for placeholders, then restored |
| Schemas | `libs/cipher-schemas`: `content/layout.py` (`DocumentLayout`, `Segment`, `SegmentAnchor`) and `content/translation.py` (`Translation`, `TranslationCheck`) | |
| Cache | `libs/cipher-datastores`: `translation` table, repository, migration | look up and store translations by text hash |
| Glue | `pipelines/cipher-orchestration/…/translate.py`, `detect_language.py`; CLI `cipher translate`, `cipher detect-language` | layout → cache lookup → pyprompt for the misses → store → `write_layout` |
| API | `backend/…/routes/files.py`, chunk/search routes | calls the orchestration function, as `POST /files/{id}/summarize` does today |
| UI | `cipher-frontend/features/translation/` | Translate toggle on search hits; Original / English / Side by side in the file viewer |

It runs in three ways, all through the same code:

1. **Search results.** Browser → `POST /chunks/translate` → backend looks up each chunk's segments
   in Postgres → only uncached segments go to the `translate` model → stored → returned (~3 s for a
   20-hit page, streamed). If the model is not running, the API returns a typed error naming `pyvllm up translate`.
2. **One file, on request.** In the viewer, the user clicks English → `POST /files/{id}/translation`
   → the same path for the whole file; the writer rebuilds the DOCX / email HTML / PDF overlay.
   Opening it again later is a cache read.
3. **Bulk.** `cipher translate --dataset rag --languages fa,ru` on the GPU host, run by hand or by the
   runner's `gpu` pool, at 64 concurrent requests. Cached segments cost nothing, and every file
   then opens already translated.

**GPU.** Gemma 4 E4B in bf16 is 15 GB of weights, so it needs most of one 3090. GPU 1 holds `llm`,
which leaves GPU 0, where on-demand `ocr` takes 0.45. Either the two take turns on GPU 0 (simplest,
tested), or a quantized FP8/4-bit Gemma 4 build (~5–8 GB, not yet tested) lets both stay up.

## 3. What was tested

Corpus (`raw/`): Russian GOST technical-specification PDFs (53 pp., dense numbered requirements),
Russian and Farsi Wikipedia PDFs and DOCX on OSI / von Neumann / microservices (RTL, tables,
footnotes), a Russian Linux developer mailing list (KOI8-R, mixed Russian and English, quoted
replies, PGP footers), and 9 diagrams (Russian ABC-costing flowchart, Farsi government-structure
chart, Farsi Boeing control-surface figure, Farsi RJ45 pinout, Bulgarian 4+1 architecture view…).
1,420 segments, 1,041 unique non-English.

### Measured: throughput (one 3090 each, vLLM 0.30, bf16 unless noted)

| Model | chars/s | 150M chars (≈30k docs) on 2 GPUs | Tags kept exactly (113 multi-style PDF blocks) | Notes |
|---|---|---|---|---|
| NLLB-200-distilled-600M (CTranslate2 int8) | 18,750 | ~1.1 h | n/a | already on disk; see failures below |
| HY-MT1.5-1.8B (Tencent) | 6,257* | ~3.3 h | 53 | *eager mode: this vLLM has no native HunYuan model |
| **TranslateGemma-4B** | **8,050** | **~2.6 h** | 65 | 256 concurrent |
| **Gemma 4 E4B** | 5,567 | ~3.7 h | **99** | 64 concurrent (untuned); also reads images |
| Qwen3.8-27B INT4 (`llm`) | 898 | ~23 h | 109 | 16 concurrent; best quality |

Search-results latency (TranslateGemma-4B): 20 chunks / 14k chars all finished in **3.0 s**
(first tokens 0.4 s, streamed). One 543-char chunk: 1.2 s.

### Measured: quality (same Farsi sentence: "…which is called the von Neumann bottleneck")

| Model | Output (tail) |
|---|---|
| NLLB-600M | "…called the Von Neumann **Necklace**" (and "buses" → "passages") |
| HY-MT1.5-1.8B | "…referred to as the '**fork in the road' in Newton's theory**" |
| TranslateGemma-4B | "…which is known as the Von Neumann bottleneck." |
| Gemma 4 E4B | "…which is called the Von Neumann bottleneck." |
| Qwen3.8-27B | "…which is referred to as the von Neumann bottleneck." |

Russian GOST line `наименование, шифр ОКР, основание, исполнитель и сроки выполнения ОКР`:
NLLB "the number of the **OCTs**"; HY-MT dropped OKR entirely; TranslateGemma, Gemma 4 and Qwen: "name, OKR code, …".

### Failure modes found (each becomes a design rule)

1. **Silent omission.** NLLB dropped whole trailing sentences of multi-sentence paragraphs (median
   length ratio 0.82 on >500-char input; LLMs ≈1.0). → *length-ratio check per segment; re-run on
   failure; never feed NLLB more than a sentence.*
2. **Identifier corruption.** NLLB turned `…/20240308/6a39ae78/…` into `…/6a3978/…` inside a URL.
   For this product a wrong URL/hash/phone is worse than no translation. → *protected spans: pyselectors
   finds URLs, emails, phones, hashes, codes; they're replaced with placeholders before the model
   and checked byte-for-byte after.*
3. **Broken RTL text layers.** The Farsi Wikipedia PDF's own text layer decodes `لایه` as `الیه`
   and reverses parentheses and word order. kreuzberg also strips ZWNJ (`می‌دهد` → `میدهد`).
   Translating that text produces nonsense with high confidence. → *source-quality gate per page
   (dictionary-word rate / bidi sanity); fail → OCR that page.*
4. **OCR errors propagate.** EasyOCR read `смены` as `снены` (→ "snow-related"), `Драйвер` as
   `Ерайвер`, and split Farsi labels into letters. The acronym `ФОТ` (payroll fund) became "Photos"
   through OCR text + an MT model, but "Payroll" when Gemma 4 read the image itself. → *diagrams:
   the VLM reads and translates; the detector only supplies geometry.*
5. **VLM boxes are not trustworthy geometry.** Gemma 4's `box_2d` output was consistently offset.
   → *hybrid: OCR detector boxes + VLM text, matched by text similarity* (`scripts/hybrid_diagram.py`).
   It worked for boxed labels (demo: `demo/Iran_gov.hybrid.png`), and it fails where the detector splits a
   label into fragments, and on rotated text. A better line detector is the fix (below).
6. **Charset.** The mailing list is KOI8-R with a localized `From x на host` separator. The
   existing email path decodes this already; plain-text files need the same charset sniffing.
7. **Mixed language inside one file** (English subject, Russian body, English PGP footer).
   → *language ID per block, not per file.*

## 4. Architecture

```
            ┌──────────── on request / on render ────────────┐
file ──► segmenter(format) ──► segments + anchors ──► LID ──► protect spans
                                                    │
                       segment cache (hash, src, tgt, model) ── hit ──┐
                                                    │ miss            │
                         plain / tagged → translate (Gemma 4)         │
                              check ✗ → llm (Qwen) → else strip tags  │
                         image  → detector boxes + Gemma 4 read/translate
                                                    │                 │
                                    checks: placeholders, length ratio, tags
                                                    ▼                 ▼
                                   writer(format) ──► translated file / overlay / chunk view
```

### 4.1 Segmenters and writers (where structure lives)

| Format | Segments + anchors from | Written back as |
|---|---|---|
| Email (eml/msg) | pyparse HTML body → DOM text nodes, inline markup → `<sN>`; plain bodies by paragraph; subject; quoted blocks are ordinary segments and hit the cache | same HTML with text nodes swapped; the viewer toggles original/English per message |
| DOCX / PPTX / XLSX | OOXML: paragraph = segment, runs with differing formatting = tags; table cells, text boxes, headers/footers, comments, slide notes, cell strings (not formulas) | the same file with text replaced in place, so styles, images, numbering and tracked changes survive. PPTX: enable shrink-to-fit on boxes that grow |
| PDF with a good text layer | per-page text blocks with bbox + style runs (pypdfium2 for reading, permissive license) | **viewer overlay** (default): original page + positioned English blocks, toggle/hover. **Download**: original pages with an added overlay layer (white-out + English text, via reportlab + pypdf) so the vector original stays underneath |
| PDF scanned / failed quality gate | OCR with line boxes (pyocr gains a line-box mode) | same as above |
| Images / diagrams | line detector boxes → label groups; Gemma 4 reads + translates the whole image; matched by text similarity; unmatched labels → OCR text + `translate` | viewer overlay (positioned labels over the image) by default; rendered PNG on download |
| Plain text / markdown / csv | lines/paragraphs (csv: cells) | same layout, one-to-one lines |

PDF rewriting tools: BabelDOC / pdf2zh-next (the best-known in-place PDF translators) are AGPL, and
so is PyMuPDF, so neither should go inside a deployable service without a decision on the license.
The overlay approach avoids that problem and also avoids fonts and reflow, which is where in-place
PDF rewriting usually breaks. English text is ~10–30% longer than Russian and Farsi when the font
size is kept, so writers shrink to fit and never move boxes.

### 4.2 Language ID

`cipher detect-language`: fastText LID (lid218e, on disk; GlotLID is the drop-in upgrade) per
chunk and per segment, with a script check (Cyrillic/Arabic/CJK share) to catch short labels.
Fills `chunk.language` (column exists, all NULL) and a per-file language mix in extracted-text
metadata. It also feeds search filters ("only Farsi"), cost estimates (only non-English chars count), and
OCR language choice. It runs on CPU in minutes over `rag`.

### 4.3 Segment cache

One content-keyed table, `translation`: `id = sha256(normalized source text)`,
`source_language`, `target_language`, `model`, `text_translated`, `date_created`, plus
`is_corrected` / `corrected_by` when an analyst fixes a translation (review state as a flag + who,
the same pattern as text corrections). The translated text of a file or chunk is never stored
separately: it is rebuilt from its segments plus the anchors, which takes milliseconds.

This is a new table on purpose: no existing table is keyed by text content across files, and
dedup across files is the biggest speed-up available. The alternative is a `translation` column on
`chunk`. It is simpler but covers search results only, and it loses the cross-file dedup and the
DOCX/PDF/image paths.

Rendered artifacts (translated DOCX, overlay PDF, PNG) go into the existing content-addressed blob
store, keyed by (file sha256, target language, writer version). They can be dropped at any time,
since re-rendering from the cache takes seconds.

### 4.4 Guardrails per segment (all cheap, all automatic)

1. protected spans restored byte-for-byte, otherwise retry once with the next model, otherwise
   keep the source text for that span;
2. output/input length ratio in a per-language band, otherwise retry (catches omissions and loops);
3. tags: the same set of `<sN>` in the output, otherwise retry on `llm`, otherwise drop inline
   formatting for that block (block-level style stays);
4. target-language LID on the output (catches "translated" text that is still Russian).

Each check result is stored on the segment, so the UI can mark a weak translation.

### 4.5 Serving and GPU budget

See §2 for GPU placement. Bulk runs can also use GPU 1 if `llm` is stopped for the run.

Serving gotchas found today (fixes go into the pyvllm spec): Gemma 4 multimodal needs
`--attention-backend TRITON_ATTN` on Ampere (FLASH_ATTN is rejected), `VLLM_USE_FLASHINFER_SAMPLER=0`
(its JIT build fails here), and vLLM's venv `bin` on `PATH` (ninja).

### 4.6 Scale

Gemma 4 E4B at the measured 5,567 chars/s (64 concurrent, untuned):

| Job | Chars | `translate` on 1 GPU | on 2 GPUs |
|---|---|---|---|
| a results page (20 chunks) | 14k | ~3 s | — |
| one 50-page document | ~150k | ~30 s | — |
| all of `rag` email+document chunks (all languages) | 60M | ~3 h | ~1.5 h |
| 30k mixed documents | ~150M | ~7.5 h | ~3.7 h |

Real bulk jobs are smaller than this table: only non-English text counts (LID), and repeated
segments are free (43% of email paragraphs). Enron is effectively all English, so LID reduces
it to near zero.

## 5. API, CLI, UI

- `GET /files/{id}/translation?targetLanguage=en` → segments with anchors + translations + check
  results (cache-only; missing segments are listed). `POST /files/{id}/translation` → translate the
  missing segments, streamed, and render on request (`format=original|overlay`).
  `POST /chunks/translate {chunkIds, targetLanguage}` for search results.
- `cipher detect-language` and `cipher translate --dataset … --languages fa,ru [--groups email,document]`,
  both reusable pipeline steps (add them to `docs/cli.md`), recorded by `run_recorder` so the
  wizard's estimates work.
- UI: on search hits, a **Translate** toggle per hit plus an "auto-translate non-English results"
  setting; the English replaces the snippet, with highlight offsets mapped through segment
  alignment. In the viewer, an Original / English / Side by side switch, and overlays on PDFs and images.
  Machine translation is AI output, so it uses the annotation colour (amber) with a "Machine translation · model"
  label. Analysts can correct a segment, and the correction applies to every file that contains it.
- Keyword search across languages: translate the *query* into the dataset's languages (tiny, cached)
  instead of translating the corpus. Semantic search already works across languages.

## 6. Build order

1. **Language detection**: `cipher detect-language`, fill `chunk.language`, language filter + per-file language mix.
2. **Translation core** (pyprompt `translate` pack, no layout needed): `translation` table + migration, protected spans via pyselectors,
   `translate` spec in pyvllm, plain segments, guardrails; `POST /chunks/translate` + the Translate toggle on search hits.
3. **Email + plain text files**: pyparse layout reader/writer for email HTML and text, viewer Original/English toggle.
4. **Office files**: DOCX → PPTX → XLSX in-place writers with tags.
5. **PDF**: text-layer quality gate, block segmenter, viewer overlay, overlay-PDF download; OCR line boxes for scanned pages.
6. **Images / diagrams**: better line detector, hybrid VLM matching, image overlay.
7. **Bulk**: `cipher translate` in the runner's gpu pool, estimates, corrections UI.

## 7. Decisions for you

- Decided 2026-11-30: **Gemma 4 E4B only** (Apache-2.0). TranslateGemma (Gemma terms) and HY-MT
  (excludes EU/UK/South Korea) were dropped and their weights deleted. BabelDOC/pdf2zh-next and PyMuPDF are AGPL, hence the overlay approach.
- **Target languages**: English only at first, or any language? The cache and API take `targetLanguage` either way.
- **GPU 0 sharing**: `translate` and `ocr` take turns, or test a quantized Gemma 4 so both stay up (§2).
- **Segment cache table** vs a `chunk.translation` column (§4.3).
- **Line detector for images**: PaddleOCR PP-OCRv5 detection, Surya, or the docling layout model already on disk. Needs a bake-off on `raw/img_*`.

## 8. Eval kit (`~/data/cipher/translation-eval/`)

`raw/` corpus · `segments.jsonl` (anchored segments) · `tagged.jsonl` (multi-style blocks) ·
`out_*.jsonl` per model · `ocr_boxes.json` · `demo/*.png` overlays ·
`scripts/`: `extract_segments.py`, `make_tagged.py`, `bench_nllb.py`, `bench_llm.py`,
`latency.py`, `ocr_boxes.py`, `overlay_diagram.py`, `vlm_diagram.py`, `hybrid_diagram.py`, `serve.sh`.
Model: `~/models/translation/gemma-4-E4B-it` (the other benchmarked weights were deleted; their outputs stay in `out_*.jsonl`).
