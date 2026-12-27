# `cipher` CLI reference

Every `cipher` command, what it's for, and when you'd reach for it. The **order** to run
the pipeline in is [running-analytics.md](running-analytics.md) (the runbook); how the pipeline works is
[pipeline.md](pipeline.md); vocabulary is [glossary.md](glossary.md).

Almost every command takes `--dataset-name` or `--dataset-id`; that's left out of
the tables below. `cipher <command> --help` lists every option. Commands are re-runnable:
work is tracked per file in the `enrichment` table (or deduped on a natural key), so a
re-run picks up what's still pending.

**Keeping this set small.** A command earns a place here only if you'd run it again:
a pipeline step, or a tool for maintaining data after the code changes. A one-time repair
belongs in a migration or a scratch script that gets deleted afterwards, not here.
When you add or remove a command, update this page.

---

## Pipeline steps

What turns a directory of files into an enriched dataset, roughly in runbook order.

**Which files a text step reads.** `extract-text`, `embed-text`, `extract-selectors`, `extract-entities`,
`summarize`, `detect-language` and `translate` share four repeatable options (the request form has the
same choices):

| Option | Meaning |
|---|---|
| `--filetype-group G` | Read this group; given at all, it replaces the step's default groups |
| `--exclude-filetype-group G` | Leave a group out of the defaults without retyping the rest |
| `--filetype T` | Also read one filetype from a group that isn't read (`--filetype markdown`) |
| `--exclude-filetype T` | Skip one filetype within the groups read (`--exclude-filetype json`) |

Filetypes are the filetyper's names (`markdown`, `txtutf8`, `json`, …; the dataset page lists them).
Conflicting or no-op choices stop the step before it starts: a group or filetype both included and
excluded, excluding a group that isn't read, adding a filetype whose group is already read, or excluding
one whose group isn't. A filetype the dataset has no files of is only a warning. Extracting a filetype
doesn't embed it: `extract-text --filetype markdown` alone leaves markdown out of semantic search.

**Steps that read certain filetypes only.** `extract-images`, `ocr`, `embed-images`, `extract-locations`,
`detect-faces`, `detect-plates`, `read-identity-documents`, `find-emblems` and `map-tables` take
`--filetype T` (read only these) and `--exclude-filetype T`, limited to what each can read (`READABLE_FILES`): OCR
offers images and PDF, never emails. What a step was told to leave out is also left out by the steps that build on it.

### Stage

| Command | What it does | Notable options |
|---|---|---|
| `create-tables` | Create every Postgres table (idempotent). On an empty database, stamp it at the latest migration. | `--stamp-head` |
| `create-dataset` | Create an empty dataset. | `--description` |
| `load-files <uri>` | Stage a directory or `s3://bucket/prefix/` into a dataset: crawl it, type and hash each file, write `file` rows pointing where the files already are (nothing copied). Skips files already staged, so it resumes, and leaves out (and names) files it can't read. No analysis. | `--include`, `--exclude` (globs on the path below the uri), `--limit` |
| `extract-archives` | Unpack zip / tar (also `.tar.gz` `.xz` `.bz2` `.zst`), and 7z / rar / iso / cab when `7zz` is installed (sandboxed), into member files; encrypted members are tried with each password in the passwords file, and archives are retried when it changes (`parent_id` = the archive, bytes in the output store) and decode compressed files (`report.csv.gz`) into their rows. Nested archives pass by pass; duplicates, too-deep and self-containing archives skipped; resumes. `extract-text` runs it first. | `--max-depth`, `--max-total-gib`, `--max-ratio`, `--min-free-gib`, `--output-uri`, `--max-archive-gib`, `--sandbox best_effort|required|off`, `--passwords-file` |

### Text

| Command | What it does | Notable options |
|---|---|---|
| `extract-text` | Unpacks archives, then text and structure from each eligible file (emails and unpacking loop until nothing new turns up, then documents); records image-based pages for `ocr`. | `--filetype-group`, `--no-archives`, `--no-inline-images` (don't save images email bodies show), `--ocr-backend easyocr` (no GPU), `--chunker`, `--chunk-size` |
| `extract-images` | **Embedded images**: the images inside PDF, Office (also `.doc` / `.ppt` / `.xls`) and OpenDocument files become files found in them (`parent_id` = the document, `path` = `<document path>/<part, page-N or stream>/<name>`, bytes in the output store), so the image steps read them. EMF / WMF become PNG (a vector-only one needs LibreOffice `soffice`: missing = the document fails naming it). Full-page scans, tiny, one-colour and 1-bit images are left out; a copy of a document already read is skipped. Run after `extract-text`, before `embed-images`; a re-run adds only what is new. | `--output-uri` |
| `ocr` | Read image-based PDF pages and text-bearing images: Indra OCR, in-process on CPU; keeps where each text block sits. Images pass a CLIP "has text" gate first; an analyst's `has_text` label overrides it (labelled has text: read; not has text: never read). | `--workers`, `--all-images`, `--clip-threshold`, `--force`, `--concurrency` |
| `embed-text` | Chunk and embed extracted text into the search store. A load adding 20%+ of the chunk table rebuilds the search indexes once at the end; a smaller one inserts into them. Finishes by anchoring mentions to their chunks (`mention.chunk_id`). Defaults to `--device cpu`. | `--chunk-size`, `--chunk-overlap`, `--max-pages`, `--skip-email-state`, `--device` |
| `summarize` | Short AI summary per file (documents, emails, tables, code, and images read by the model itself; only the summary is stored). Opt-in: one LLM call per file. | `--filetype-group`, `--limit`, `--language` |
| `detect-language` | Language of every chunk (`chunk.language`, fastText lid.176 on CPU; `--detector lingua` for lingua): the search language filter and what `translate` sends. Run after `embed-text`. | `--filetype-group`, `--redetect`, `--detector` |
| `translate` | Translate non-English text into English ahead of time (Gemma 4 on pyvllm's `translate` model, started for the run if it isn't up). Optional: hits and files are also translated on request. Cached by passage, so repeats and earlier translations cost nothing. `--all-pages` also translates every page of each file's English view (otherwise a page is translated when first opened). | `--filetype-group`, `--concurrency`, `--limit`, `--all-pages` |

### Images and faces

| Command | What it does | Notable options |
|---|---|---|
| `embed-images` | CLIP image embeddings (and, with `--classify`, tag scores). | `--classify`, `--min-image-side`, `--device` |
| `train-image-heads` | Train one small classifier per image tag from analyst labels. Re-run as labels grow. | `--tag`, `--min-positives` |
| `score-image-heads` | Score embedded images with the trained tag heads. | `--tag`, `--min-score` |
| `extract-locations` | EXIF GPS → map points. No model. | |
| `detect-faces` | Face detection, embedding and quality score. | `--min-image-side`, `--device` |
| `detect-plates` | License plates on vehicles in photos (pyalpr): confident reads become `license_plate` selectors, the rest stay as suggestions. Check a `--limit` sample first. | `--device`, `--min-image-side`, `--limit` |
| `read-identity-documents` | Passports, ID cards, permits, visas and licences in images and PDFs: candidates by MRZ, document words or CLIP score; Indra OCR + pyiddoc MRZ checks + the local LLM read the fields (checked MRZ values win). Stores `identity_document` rows; each document (not a specimen) becomes a structured record (holder name, date of birth / nationality / sex / place of birth, and the number as a `passport` / `national_id` / `driving_licence` selector) that `resolve-entities` matches to a person, then links the document, its other name forms and the portrait. Document photos where `detect-faces` found no face are searched again, turned and at a larger detector size. Run after `ocr`, `embed-images` and `detect-faces`, and before `resolve-entities`. | `--face-model-dir`, `--face-model-device`, `--clip-threshold`, `--max-pages`, `--concurrency`, `--workers`, `--model`, `--limit`, `--rescan`, `--rebuild` |
| `find-emblems` | **Emblems**: logos, crests and seals among the dataset's images (zero-shot CLIP + size / aspect / colour rules, analyst labels override), checked and read by the local vision model (wordmark, recognized owner) ([emblems.md](emblems.md)). | `--threshold`, `--no-read` |
| `match-emblems` | Propose owners (organizations, clubs) for unassigned emblems by name read in them and by appearance; look-alikes of an analyst's decision are assigned or rejected. | `--min-similarity`, `--max-hash-distance` |
| `match-faces` | Propose face → person matches from each person's reference faces and the average and a few varied ones of their verified faces. | `--similarity`, `--verified-only`, `--reset` |
| `reject-similar-faces` | Auto-reject faces that look like ones an analyst marked "not a face". Re-run after review. | `--similarity` |
| `cluster-faces` | Group unassigned faces into unnamed persons. | `--similarity`, `--min-faces`, `--reset`, `--reset-verified` |
| `link-face-cooccurrence` | Rebuild `appears_in_photo_with` edges from current face state (prunes stale ones). Run after face review. | `--min-verified-photos` |

### Mentions

| Command | What it does | Notable options |
|---|---|---|
| `extract-selectors` | Phones, emails, websites, IBANs, … from text, as selector mentions. Links each website to the organization named like it. Phones get a country only when the number states one. | `--filetype-group`, `--rescan` |
| `extract-entities` | Person / organization / location names (NER) and relations; skips quoted copies of emails already in the dataset. | `--extractor nerd\|gliner\|llm`, `--threshold`, `--rescan` (keeps resolutions), `--matching` (rescan only texts matching a regex) |
| `extract-llm` | Entities, relations and events in one LLM call per email (fewer calls than `extract-entities --extractor llm` + `extract-events --llm`). | `--tasks`, `--docs`, `--limit`, `--yes` |
| `extract-events` | Events from `.ics` files; `--llm` adds email bodies behind a GLiNER gate. | `--llm`, `--llm-only`, `--travel-only`, `--gate-threshold` |
| `extract-contact-entities` | vCards → contacts → resolver-ready mentions. | |
| `extract-signatures` | Each sender's **email signature**: person, organization → unit chain, role, address (with its city from the gazetteer), phones / emails / website, plus the relationships between them. Reviewed on the Entities page's *Email signatures* tab. | `--rebuild`, `--include-bulk`, `--limit`, `--concurrency` |
| `extract-relationships` | Directed `emailed` edges between email address selectors, then mailing-list `group` entities (`has_selector` to the list address, `member_of` from posters; re-run after `resolve-entities` to add members), and distribution-list groups for `dl-…` addresses (members unknown). | `--rebuild` |
| `graph-analytics` | Communities, PageRank, betweenness, layout and outlier scores for a dataset's graph, filed in `entity_graph_metric`, plus owner suggestions for unowned addresses from shared contacts; shown on `/graph` → Communities (each run also stores the community summary and top outliers that page opens on). Run after `extract-relationships` and `resolve-entities`. | `--projection`, `--resolution`, `--no-exclude-role-addresses`, `--copied-together-weight` (0 = direct email only), `--max-recipients` |
| `sync-graph` | Copy entities and relationships into the optional Neo4j read model (needs `NEO4J__*`). | `--rebuild` |

### Tables

| Command | What it does | Notable options |
|---|---|---|
| `map-tables` | Profile tabular files and propose a column → ontology mapping per header layout (reviewed on `/tables`). | `--reprofile`, `--repropose`, `--region` |
| `emit-tables` | Write mentions, map points and edges for tables whose mapping is verified; then `resolve-entities`. | |

### Resolve

| Command | What it does | Notable options |
|---|---|---|
| `resolve-entities` | The whole resolution stage: same names, match names, match new entities, places (gazetteer), links and suggestions. Incremental unless `--full`. | `--full`, `--concurrency`, `--skip-locations`, `--auto-threshold`, `--review-low` |
| `resolve-locations` | Just the places step: location mentions → global place entities. Re-run alone after adding a custom place (`custom_places.jsonl`). | |
| `resolve-event-links` | Just the event step: participant and place links → entities / locations. Re-run after `extract-events`. | |
| `profile-dataset` | Recompute the dataset profile behind the dataset page's overview. | `--all` |

---

## Maintenance

For keeping stored data right as the code changes, undoing a step, or seeing where a
dataset stands.

### After changing normalization code: `rekey`

Names, the resolver's name-key index and selector values are stored already normalized.
After changing the code that normalizes them, `rekey` brings existing rows in line with
what a fresh extraction would write, so old and new spellings of one thing still meet.
It runs the first four parts unless you narrow it (`--filetypes` only when asked), and is idempotent.

| Part | Run after changing | What it does |
|---|---|---|
| `--names` | `normalize_name` (`cipher.datastores.postgres.utils`) | Re-keys name mentions, entity display keys and name-group resolutions; trims quotes and possessives off name spans. **Follow with `resolve-entities`** so duplicates the old keys made get folded. |
| `--name-groups` | `name_group` triggers or the Resolve queue's counts (`repositories/name_group.py`) | Recounts every name group (the Resolve queue's precounted rows) and every entity's mention counts (`entity_evidence`, which entity lists filter and sort on). Normally unneeded: triggers on `mention` mark touched rows stale and each resolution run recounts them. |
| `--name-keys` | cipher-names (`entity_keys`) | Rebuilds the `entity_name_key` index. Add `--purge-name-keys` (all datasets only) after a `KEYS_VERSION` bump. Entity writes keep it current otherwise. |
| `--selectors` | pyselectors (packs, normalizers, validators) | Refreshes each selector's attributes (merged over the stored ones); a value that now normalizes differently is re-keyed with its mentions, folding into the selector that already has the new value. Values that no longer validate are reported, never deleted. |
| `--filetypes` (opt-in, reads every file) | filetyper (registry, heuristics, compression look-inside) | Re-types files: type fields, `is_encrypted`, plus `compression` for a file found compressed (`report.csv.gz` → csv, `logs.tar.gz` → tar). Hashes untouched. Not part of the default run. |

Always look first: `cipher rekey --dataset-name rag --dry-run` counts what would change
and writes nothing.

### Vector indexes: `vector-indexes`

A kNN search inside a filter (one dataset, a sender, a date range) ranks every matching row exactly when
there are at most `EXACT_SCAN_LIMIT` (20,000, `vector_search.py`) of them. Above that, a dataset with its
own partial HNSW index is searched through it; otherwise the shared index is walked until enough rows pass
the filter. `embed-text` and `embed-images` build or drop their dataset's index as their last step.
`cipher vector-indexes` does it for every dataset at once (chunks and images): run it after deleting a
large dataset, or for one embedded before the embed steps did this. It builds concurrently, so searches
keep running, and skips a repository served by Elasticsearch. `--dry-run` lists what it would do.

### Undo and retry

| Command | What it does |
|---|---|
| `retry-failed <analytic>` | Put one analytic's failed rows back to pending (`cipher retry-failed signature_extraction --dataset-name rag`); re-run that step to process them. |
| `reset-text` | Delete indexed text chunks and set extraction/embedding back to pending (changed chunk size or embedding model). Chunks of texts another dataset also holds are kept; `--all-datasets` clears every dataset's. |
| `reset-entities` | Delete the extraction-built entity layer (manual entities are kept); then re-run the mention steps. |
| `reset-events` | Delete extraction-built events (manual / verified / added-to-graph kept). |
| `extract-signatures --rebuild`, `extract-relationships --rebuild`, `match-faces --reset`, `cluster-faces --reset` | Per-step redo, on the step itself. |

### Status and housekeeping

| Command | What it does |
|---|---|
| `stats` | File inventory and enrichment status for a dataset. |
| `estimate` | Remaining wall time per enrichment, from measured rates (this computer's, else other computers'). |
| `rates` | Measured throughput (median seconds per unit) and recent runs. |
| `download-models` | Fetch every model into `MODEL_DIR` at once; re-run to resume. `--only <model>` (repeatable), `--model-dir` |
| `check-computer` | Time every step on the sample files, so a new computer has estimates before its first dataset. Needs workers running. `--folder`, `--with-llm/--no-with-llm` |
| `sync-search` | Bring the Elasticsearch read-model indices up to date with Postgres (rows changed since the last sync). Deleted rows are found by count (reconciled automatically) and deleted child rows by triggers that mark their parent changed. `--index`, `--dataset-id`, `--rebuild`, `--reconcile/--no-reconcile` |
| `datastores` | Which backend implements each repository the API reads (implemented / planned / unsupported), the one configured by `DATASTORE__*`, and methods not built yet. |
| `prune-search-history` | Delete unsaved search records not run recently (saved searches kept). `--days` |

### Users, membership and decks

Who can see which datasets and decks ([access-control.md](access-control.md) §4). Output is JSON; changes reach
the API within `access_cache_seconds`.

| Command | What it does | Key options |
|---|---|---|
| `access users` | Every user, whether they're an admin, and how many datasets they're a member of. | |
| `access add-user` | Add a user (no-op if the email exists). | `--email`, `--name`, `--admin` |
| `access grant` / `access revoke` | Make a user a member of datasets or decks, or take them out. | `--email`, `--dataset` (repeatable) |
| `access show` | The datasets and decks a user can see, as a member or because they're open. | `--email` |
| `access members` | Who is a member of a dataset or deck. | `--dataset` |
| `access sync` | Make memberships match a CSV of `email,dataset` rows (e.g. an entitlement export); unlisted users are untouched. | `--file`, `--dry-run` |
| `deck create` | Create a deck (curated knowledge, no files). | `--name`, `--description`, `--open` |
| `deck attach` | Add entities to a deck so its members can see them. | `--deck`, `--entity-id` (repeatable) |

### Running plans

| Command | What it does | Key options |
|---|---|---|
| `worker` | Run approved plan steps from the database on this host ([pipeline.md](pipeline.md) §4): claims the next step its pool can run, runs the `cipher` command, heartbeats, stops a step when it's cancelled. One per host and pool; Ctrl-C drains, twice interrupts. | `--pool cpu\|gpu`, `--slots`, `--gpu` (repeatable), `--llm-cap`, `--max-hosts-per-step`, `--strict-version`, `--log-dir` |
| `runs` | What is queued or running right now, across hosts: each step's host, worker pid, step pid, log file and last heartbeat, or what a queued step waits for. On a host: `tail -f <log>`, `ps -g <pid>`. | `--here` (this host only) |

---

## Measurement and evaluation

For deciding whether a change made things better. No dataset writes except where noted.

| Command | What it does |
|---|---|
| `benchmark-ingest` | Real ingest throughput (file typing, email / document extraction) over a local directory. |
| `benchmark-storage` | Postgres upsert / read latency and on-disk size for extracted text (writes, then deletes, unless `--keep`). |
| `profile-table` | Type one table's columns onto the ontology and print the proposed mapping. |
| `eval-table-typing` | Compare column-typing detectors on labelled or synthetic messy tables. |

Evaluation scripts outside the CLI live in `scripts/`. `eval_signatures.py` scores
`extract-signatures` on a synthetic multilingual set; `bench_global_search.py` and `make_scale_bench.py` time global search;
`make_signature_demo_emails.py` and `seed_org_chart_demo.py` build synthetic demo
datasets.

---

## Retired

Removed on 2026-10-07 because each did a one-time job (or a job the pipeline now does on
its own). Don't bring them back as commands; write a migration or a throwaway script.

| Was | Now |
|---|---|
| `refold-names`, `backfill-entity-name-keys`, `refresh-selectors` | `rekey --names`, `--name-keys`, `--selectors` |
| `backfill-mention-chunks` | the end of `embed-text` |
| `score-faces` | `detect-faces` scores quality as it detects |
| `backfill-exif-locations` | `extract-locations` |
| `reclassify-domains` | `extract-entities` drops website spans; `extract-selectors` links websites to organizations |
| `sync-chunk-entities` | `sync-search` projects chunks with their mentions into `cipher-chunks` |
| `scripts/backfill_person_entities.py` | person entities are created with the person |
