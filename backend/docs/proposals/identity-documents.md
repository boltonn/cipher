# Identity documents

**Partly built.** On 2026-12-10: the MRZ reader (`analytics/pyiddoc`), the Gemma 4 reading pack
(pyprompt `identity_document`) and the benchmark (§6). On 2026-12-11: the `identity_document` table and
`cipher read-identity-documents` (§7). Later that day: each document became a structured record that
`resolve-entities` matches (holder name, attribute claims, number selector incl. the new
`driving_licence` type), resolution steps that attach the claims, fill agreeing date of birth / sex,
merge birth-date twins and link documents to their holder, and the review API + UI (§5). On 2026-12-12:
the name + date-of-birth suggestion and the "also seen" values (person page). Not wanted: barcodes, merging
a card's front and back. Porting:
[integration/identity-documents.md](../integration/identity-documents.md). This covers passports, ID cards, residence permits, visas and driving licences found in a
dataset, usually as photos or scanned PDF pages. Each one is found, its fields are read, and it is kept
as a record. It names a **person** entity and gives that person a named face. Every AI-read field can be
corrected.

| Decision | Answer (2026-12-10) |
|---|---|
| Storage | new `identity_document` table, plus a person entity and a document-number selector |
| Person | created automatically as a provisional entity |
| LLM | Gemma 4 E4B, the production model, already served by pyvllm (`translate`, :8012, one image per request); Qwen is gone |
| Benchmarks | public sets may be downloaded |
| Fields | **for review**, see §3 |
| SSN (2026-12-11) | not a `document_type` (types are what an MRZ or printed zone states); a `national_id` selector, subtype `us_ssn` |
| Barcodes (2026-12-13) | **not wanted**: their exact fields matter mainly for US licences, which aren't a priority |

---

## 1. Finding documents

Documents are rare, so this step must not miss them. Each image and each PDF page is checked in order
of cost:

1. **MRZ in the OCR text.** Lines of `A–Z 0–9 <` that are 30, 36 or 44 characters long.
2. **Keywords in the OCR text** in the target languages (PASSPORT / PASSEPORT / ПАСПОРТ / 护照 / گذرنامه,
   "identity card", "date of birth" …).
3. **CLIP zero-shot** to begin with ("a photo of a passport data page"). Once enough documents have
   been confirmed or rejected, an `identity_document` tag head replaces it.

A rejection ("not an identity document") becomes a negative example, the same way face rejection works.

## 2. MRZ parsing

**Built** in `analytics/pyiddoc` (see its README). MRZ parsing becomes its own analytic and **stops being
a selector.** pyselectors keeps the `passport`
and `national_id` *number* selectors. They are produced from a document's number, never from the whole
MRZ block. MRZs found in plain text (pasted into an email) go through the same parser.

- **All ICAO 9303 formats**:
  - TD1 (3×30, ID cards)
  - TD2 (2×36)
  - TD3 (2×44, passports)
  - MRV-A / MRV-B (visas)
- **Every check digit**, plus the composite check digit.
- **Repair of OCR errors**: try the common OCR-B confusions (0/O, 1/I, 2/Z, 5/S, 8/B, `<`→K/C) until
  the check digits pass. Each repair is recorded.
- **Country rules in a registry**, one entry per country. Each needs checking against its
  specification before it goes in:
  - Germany's `D` (not `DEU`)
  - the pre-2021 French national ID card (2×36, not ICAO)
  - the Russian internal passport (Cyrillic transliterated into the MRZ, issue date and issuing
    department code in the optional data)
  - personal numbers in the optional data, which carry their own national checksum (reuse the
    pyselectors national-id validators)
  - special codes: `UNO`/`UNA`/`UNK`, `XXA`/`XXB`/`XXC`/`XXX`
- **Unknown date parts** (`<<` or `XX` for day/month) stay unknown and are never filled in.
- **OCR line damage**: both lines read as one line, a line split into fragments, `<` read as `-`
  or as `K` throughout. The name tail is repaired only when it is three or more K's, so names ending
  in K survive. A single separator read as K (`ANNAKMARIA`) is left for the name cross-check against
  the printed name.
- Still to do: `pyselectors` keeps its old MRZ validator until the pipeline step moves passport
  numbers over; a real Russian internal passport to verify that rule; more national rules.

## 3. Fields (for review)

One row per document **image** (sha256 + page), as built. The front and back of one ID card are two rows
that share a person through the number selector; merging them into one row is not built. Dates are `date_*` columns. A partial date (year only, or year and month) stays in `fields`
with its precision, and the column holds a value only when the whole date is known.

**Columns**

| Field | Type | Notes |
|---|---|---|
| `id` | str | |
| `dataset_id` | str | access follows the dataset (RLS) |
| `sha256` | str | the image, or the PDF the page belongs to |
| `page_number` | int \| None | PDF page |
| `bounding_box` | JSONB | where the document sits in the image (several can share one photo) |
| `document_type` | enum | `passport`, `identity_card`, `residence_permit`, `visa`, `driving_licence`, `travel_document`, `other` |
| `mrz_format` | enum \| None | `td1`, `td2`, `td3`, `mrv_a`, `mrv_b`; None when there is no MRZ |
| `issuing_country` | str \| None | ICAO code (ISO 3166 alpha-3 plus the ICAO extras) |
| `issuing_authority` | str \| None | as printed |
| `document_number` | str \| None | |
| `personal_number` | str \| None | national number / MRZ optional data |
| `surname` | str \| None | Latin as printed in the visual zone (the issuing country's own transliteration) |
| `given_names` | str \| None | |
| `surname_native` | str \| None | original script, when printed |
| `given_names_native` | str \| None | |
| `native_script` | str \| None | ISO 15924 code (`Cyrl`, `Arab`, `Hans` …) |
| `surname_mrz` | str \| None | MRZ name (ICAO transliteration, `<` → space) |
| `given_names_mrz` | str \| None | |
| `is_name_truncated` | bool | the MRZ cut the name to fit (last character of the name field is not `<`) |
| `nationality` | str \| None | ICAO code |
| `date_of_birth` | date \| None | full dates only |
| `sex` | enum \| None | `female`, `male`, `unspecified` (MRZ `X`/`<`) |
| `place_of_birth` | str \| None | as printed; resolved to a place entity by the gazetteer |
| `date_of_issue` | date \| None | |
| `date_of_expiry` | date \| None | |
| `mrz` | str \| None | raw MRZ, as read (after repair) |
| `is_mrz_valid` | bool \| None | every check in `mrz_checks` passes |
| `mrz_checks` | JSONB | one entry per check, below |
| `mrz_repairs` | JSONB | OCR misreads changed to make the checks pass: `{line, position, read, repaired}` |
| `is_specimen` | bool | printed SPECIMEN / sample documents; never creates a person |
| `face_id` | str \| None | the portrait on the document |
| `person_id` | str \| None | the person entity the document names |
| `details` | JSONB | type-specific, below |
| `fields` | JSONB | per field: `{value, raw, source, confidence, box, precision}` |
| `is_corrected` / `corrected_by` / `date_corrected` | | an analyst edited a field |
| `date_rejected` / `rejected_by` | | not an identity document |
| `date_created` / `date_updated` | | |

`source` is `mrz`, `llm`, `ocr` or `user`. On disagreement, MRZ fields whose check digits pass win, and
the field is flagged for review.

**`mrz_checks`**: every check is kept, so the review view can mark exactly which part is wrong.

```json
[
  {"check": "document_number", "line": 2, "start": 0, "end": 9, "digit": "6", "computed": "6", "is_valid": true},
  {"check": "date_of_birth", "line": 2, "start": 13, "end": 19, "digit": "2", "computed": "4", "is_valid": false},
  {"check": "composite", "line": 2, "start": 43, "end": 43, "digit": "8", "computed": "0", "is_valid": false},
  {"check": "personal_number", "scheme": "lt_personal_code", "is_valid": true},
  {"check": "name_transliteration", "is_valid": true}
]
```

- **ICAO checks** come from the format: document number, date of birth, date of expiry, optional data
  or personal number, and composite. A visa has no composite check.
- **National checks** come from the country registry, for example the checksum of a personal number.
- **Cross-checks** compare zones. `name_transliteration`: the native name, transliterated with the
  ICAO 9303 table, should equal the MRZ name. Other cross-checks compare the printed date of birth,
  expiry and number with the MRZ.
- In `fields`, each field records which checks cover it, so a field whose check failed is shown as
  invalid without recomputing.

**Names and aliases.** One person can appear under up to three spellings: the native script, the
printed Latin, and the MRZ form. They differ often; for example, Russian passports before and after
2013 used different transliterations. Every distinct form becomes an **alias** of the person; forms
that are the same after `normalize_name` are added once. The display name follows the usual rule
(most descriptive). A truncated MRZ name is never used as an alias when a full printed name exists.
Matching across documents compares the forms through `cipher.names` (`to_latin`, plus the ICAO table).

**`details` by document type**

- ID card / residence permit: `address`, `height`, `eye_colour`, `permit_type`, `remarks`
- Visa: `visa_type`, `entries`, `date_valid_from`, `date_valid_until`, `duration_of_stay`,
  `place_of_issue`, `passport_number`, `remarks`
- Driving licence: `categories` (each with dates), `address`, `restrictions`

## 4. Knowledge it produces

Specimens produce none of these.

- **A provisional person** with name, date of birth, sex and nationality. Every name form (native,
  printed Latin, MRZ) becomes an alias (§3). Matching:
  - same document number on an existing selector → same person
  - name + date of birth → merged when auto-created (birth-date twins), else a suggestion on the person page
  - name alone → never matched
- **A `passport` / `national_id` selector** with a `has_selector` edge.
- **Place of birth** and nationality as attributes of the person (no place entity).
- **The portrait** becomes a named representative face for the person.
- **Conflicts are shown on the entity, never merged quietly:**
  - same face with different names
  - one person with two nationalities
  - different dates of birth

## 5. Correction (built 2026-12-11)

Entities → **Identity documents** lists every document (holder, type, number, MRZ status, where found;
"Not documents" shows rejected ones). Each opens beside its page image with every field editable;
machine-read values are amber with their source (MRZ ✓ / read by model / caption) and the value the
other source read. Saving makes the edited fields `source: user`, sets `is_corrected` (the pipeline never
re-reads the row) and re-writes the document's record, so the next `resolve-entities` matches the
corrected name, number and date of birth. "Not an identity document" removes the record and unlinks the
person; Restore writes it again. Person and entity pages show the person's documents.

The MRZ is editable in the same dialog and re-checked as it is typed (`POST /identity-documents/check-mrz`,
pure: pyiddoc parse, nothing stored). Each check shows its printed digit and the one it should be, and
the number and date fields show whether their value gives the MRZ's printed check digit (a field that
gives it while the MRZ check fails means the MRZ was mis-read, not the field). **Use MRZ values** copies
only what the MRZ vouches for: a checked field whose check passes; country, sex and the MRZ name spelling
only when every check passes. Saving stores the corrected MRZ (`mrz` in the correction) with its checks
and re-checks every field, so the result shows straight after saving.

## 6. Benchmark: Gemma 4 structured output vs OCR + parsing

Gemma reads only the printed fields. Asked to copy the MRZ, Gemma 4 E4B loops on `<` until it hits the
token cap, so the MRZ always comes from OCR + pyiddoc. Images go at Gemma's largest budget (1120 tokens;
the default 280 can't read card print).

| Config | Reads fields from |
|---|---|
| A | Indra OCR + MRZ parser + label rules for the printed zone |
| B | Gemma 4, image only, JSON schema (guided decoding) |
| C | Gemma 4, image + OCR text, JSON schema |
| D | C, with document number and dates from the MRZ where their check digit passes, and codes / sex where every check passes |

**Measures**

- **Finding documents**: how many documents are found and how many false hits. The negatives are hard
  ones from real datasets: boarding passes, bank cards, business cards, tickets.
- **Fields**: per field, the exact-match rate and character error rate. Name and date of birth are
  reported separately, because they create the person.
- **MRZ**: how often the check digits pass, before and after repair.
- **Speed**: pages per second, CPU vs GPU.

Script: `scripts/benchmarks/eval_identity_documents.py`.

**First run, 2026-12-10.** 150 DocXPand test images (10 per template side), Gemma 4 E4B, Indra OCR with
8 CPU workers. Another job shared the GPU and CPU, so the times are rough. Rows and summary are in
`~/data/cipher/benchmarks/identity-documents/runs/2026-12-10-gemma4-e4b`. Exact match (case, accent
and punctuation folded):

| Field | n | MRZ only | Gemma | Gemma + OCR text | Merged |
|---|---|---|---|---|---|
| surname | 120 | 32% | 76% | 77% | **78%** |
| given names | 120 | 24% | 66% | 76% | **78%** |
| date of birth | 120 | 37% | 62% | 68% | **76%** |
| date of expiry | 130 | 36% | 56% | 61% | **74%** |
| document number | 120 | 35% | 48% | 50% | **70%** |
| sex | 110 | 55% | 86% | 83% | **93%** |
| nationality | 120 | 43% | 46% | 45% | **62%** |
| issuing country | 80 | **74%** | 12% | 12% | 66% |
| date of issue | 80 | n/a | 69% | **81%** | **81%** |
| place of birth | 90 | n/a | 54% | **61%** | **61%** |
| issuing authority | 60 | n/a | 48% | **63%** | **63%** |
| address | 40 | n/a | 70% | **70%** | **70%** |

- **Merging wins on every field the MRZ covers.** Gemma reads printed-only fields that OCR + parsing
  cannot.
- **MRZ found in 60 of 80 images that have one**; 50 pass every check, 25 needed repairs. Twenty
  were missed because the OCR never produced the zone (scene photos, tilted cards).
- **Gemma writes country names, not codes** ("Pileane" for PIL). This hurts nationality and issuing
  country. The DocXPand countries are fictional, so real documents (which print both) should do better.
- **Document type: 73%.** The backs of ID cards and residence permits come back as `other`.
- **Median time per image:** OCR 11.6 s (CPU, shared), Gemma 4.4 s.
- 6 Gemma reads of 300 failed schema validation (a required field missing) and were scored as empty.

**Second run, 2026-12-11** (same 150 images, `runs/2026-12-11-rules-mrz-hints`). This run adds:
- the caption rules (`pyiddoc.read_printed`), on their own and with the MRZ
- Gemma given the MRZ values whose checks passed (`llm_ocr_mrz`), on its own and with the MRZ
  overriding (`merged_mrz`)

| Field | Rules | Rules + MRZ | Gemma + OCR | Gemma + OCR + MRZ values | Merged | Merged (MRZ values) |
|---|---|---|---|---|---|---|
| surname | 32% | 43% | 76% | 78% | 78% | **79%** |
| given names | 22% | 32% | 74% | 74% | **78%** | 77% |
| date of birth | 32% | 56% | 67% | **82%** | 76% | 76% |
| date of expiry | 35% | 57% | 60% | **77%** | 74% | 74% |
| date of issue | 20% | 20% | 82% | **85%** | 82% | **85%** |
| document number | 4% | 36% | 49% | 59% | **70%** | **70%** |
| nationality | 23% | 52% | 44% | 58% | **62%** | **62%** |
| place of birth | 17% | 17% | 61% | **66%** | 61% | **66%** |
| issuing authority | 15% | 15% | 67% | **70%** | 67% | **70%** |
| sex | 26% | 58% | 83% | 91% | 93% | **94%** |

- **The caption rules are weak on these images.** DocXPand cards are photographed in scenes, and the
  OCR splits columns and garbles captions, so most captions never meet their value. They add little
  over the MRZ alone. They stay in pyiddoc for a CPU-only fallback and as a printed-vs-MRZ
  cross-check, and need re-testing on real scans before anything relies on them.
- **Giving Gemma the checked MRZ values helps more than anything else tried.** Dates rise 15 points,
  and the fields the MRZ doesn't cover also improve slightly, probably because the MRZ values anchor
  the reading. Overriding afterwards still matters for the document number (59% → 70%).
- **Recommended pipeline (`merged_mrz`):** OCR → MRZ parse → Gemma with the image, the OCR text and
  the checked MRZ values → checked MRZ values override.

**Next, in order of expected gain**

1. Re-OCR a crop of the bottom band when no MRZ is found.
2. The printed-vs-MRZ name cross-check, which also repairs `<` read as K.
3. Map country names to ICAO codes.
4. Treat a card back with an MRZ as the same document type as its front.
5. A small real set (MIDV-2020 plus our own documents) before trusting any number above, since
   DocXPand is synthetic.

**Data**

| Set | Licence | Use |
|---|---|---|
| DocXPand-25k (synthetic, TD1/TD2/TD3 IDs, passports, residence permits) | CC BY-NC-SA 4.0 | downloaded to `~/data/cipher/benchmarks/identity-documents/docxpand-25k` |
| MIDV-2020 (1000 mock documents, 10 types; photos, scans, video frames; 124 GB) | accept-licence form, citation required | needs the user to request access |
| MIDV-500 (50 types, public-domain sources) | not stated | FTP mirror |
| SIDTD (forgeries built on MIDV-2020) | CC BY 4.0 | later: forgery detection |
| Real negatives and the few real documents in our datasets | own | small hand-checked set |

## 7. Pipeline step (built 2026-12-11)

`cipher read-identity-documents` (see [cli.md](../cli.md)):

1. **Candidates:** an MRZ or document words in a file's OCR'd text, or an image's CLIP score ≥ 0.5,
   which is kept as the file's `identity_document` tag score.
2. **Reading:** each candidate page is OCR'd again with Indra, its MRZ parsed, then Gemma reads it as in
   `merged_mrz` (§6).
3. **Deciding:** Gemma's `is_identity_document` decides. An MRZ whose every check passes keeps the
   document regardless.
4. **What a document creates:** a person (§4), a selector, the portrait link and mentions.
   - The person is reused when the number is already a selector, or when an earlier document has the
     same type and number. Licences need the second rule: they have no selector type.
   - `--rebuild` drops all of this step's output except analysts' work.

**First run on `rag`** (1,404 images, 664 documents; 2026-12-11):

| | |
|---|---|
| Candidates | 156 files: 84 document words, 64 CLIP, 32 MRZ (a file can have more than one reason) |
| Documents | 18 images (32 files): 8 passports (3 numbers, 6 with every MRZ check passing), 9 US driving licences (5 numbers), 1 `other` |
| People | 8 provisional people; 3 passport selectors; 5 portraits linked (faces exist on only some images) |
| Time | about 6 minutes for 156 files (Indra on CPU, Gemma on GPU 1) |

Fixes the run needed:
- **Gemma's padded answer.** On a non-document, Gemma answers `"is_identity_document": false`, then
  pads with whitespace to the token cap, because every field is required. That cut-off answer is now
  kept (`LlmIdentityDocument.not_a_document`). It happened on 23 of 156 pages, nearly all icons,
  photos, flyers and papers. A real model failure with no MRZ now fails the file, so it is retried
  rather than counted as not a document.
- **MRZ from the stored text.** Indra's fresh OCR missed two MRZs that the stored OCR text had. The
  stored text is now used for an image or a one-page PDF.
- **Repairs.** A repaired MRZ value no longer overrides a different value from Gemma (§2).

**Still open** (2026-12-12; country names → ICAO codes, the review view and the `driving_licence` selector are built)
- ~~Name + date-of-birth suggestion~~ **built 2026-12-12**, on the person page rather than Verify (Verify only
  lists auto-created entities, and birth-date twins already merges those): people with the same full date of
  birth, an agreeing name and no sex conflict show as "Possibly the same person" with a Review merge button,
  and lead the merge dialog's suggestions (`reasons`: same date of birth / faces look alike).
- ~~"Also seen" conflicting values~~ **built 2026-12-12**: the person page's "From the data" section
  (knowledge-model.md §2). The first real conflict: a model-read US licence date against a passport's checked
  MRZ, day and month swapped.
- Barcode reading (PDF417 / QR): dropped 2026-12-13, not wanted (mainly US licences).
- Place of birth stays a person attribute, not a place entity with a `born_in` edge (decided 2026-12-13): it is
  for knowing about the person and for resolution, where an agreeing place of birth now counts as moderate
  support (`_f_attribute_agreement`; a different one counts for nothing, since a city and a state can both be right).
- Front and back of one card stay two rows; merging them is dropped (not wanted).
- Precision on non-documents: 1 `other` was kept; review the candidates before trusting the counts.

