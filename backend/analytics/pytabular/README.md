# pytabular

Profiles messy tabular files (csv/tsv, xlsx/xls/ods, parquet, json/jsonl) without loading them
into memory, and types their columns onto the CIPHER ontology: entity attributes (names, dates of
birth, addresses, coordinates, ...), selectors (phones, emails, IBANs, ...), edge attributes
(amounts, dates) and keys. It groups the typed columns into per-row entity **slots**
(`sender` = person[name, phone]) and proposes **edges** between them. The output is a
`TableMapping` (`cipher.schemas.ingestion.table_mapping`).

How Cipher stores a mapping, has an analyst verify it, and writes it to the graph: [In Cipher](#in-cipher).

```
open → sniff encoding/delimiter → sample (head + spread) → find header → profile columns →
detectors (cascade) → decide field types → pair coordinates → slots + edges → TableMapping
```

## Use

```bash
cipher profile-table path/to/file.xlsx --summary               # mapping JSON
cipher profile-table file.csv --mapping edited.json            # re-evaluate around user edits
cipher eval-table-typing                                        # synthetic messy tables
cipher eval-table-typing --labels labels.yaml --combos "header,validators;header,validators,llm"
uv run pytabular-api                                              # POST /profile
```

`labels.yaml`:

```yaml
- path: /data/subscribers.csv
  sheet: null                 # optional, Excel sheet name
  columns:                    # header text or `#<index>` -> field type
    "ФИО": person.full_name
    "#3": selector.phone
```

## Building blocks

| Need | From |
|---|---|
| validate a bare cell as phone/email/IBAN/IMEI/passport/plate/MAC/... | `pyselectors.resolve_cell` |
| coordinates in a cell (decimal, DMS, hemispheres, pairs) | `pyselectors.parse_degrees` / `parse_coordinate_cell` |
| words that name a selector column (`телефон`, `госномер`, `bssid`) | `pyselectors.cue_words` (strong cues only, weight ≥ 0.2) |
| country / city / region names | `cipher.places.Gazetteer.candidates` |
| person names, scripts, nicknames | `cipher.names` (`fold`, `dominant_script`, `canonical_forms`), `guess_actor_type` |
| zero-shot column classification | pygliner `classify` |
| whole-cell NER | nerd `infer_batch` |
| enum-locked LLM output | pyprompt `columns` pack |

**Nothing selector-shaped lives here.** Patterns, validation and cue words for selectors live in
pyselectors (passport numbers and plates are context-gated there).

## Reader (memory-safe)

- **csv/tsv.** BOM, then UTF-8, then charset-normalizer restricted to common legacy codepages
  (cp1251, koi8-r, cp1256, gb18030, …). The delimiter comes from `csv.Sniffer`, falling back to
  field-count consistency. Every cell is read as a string.
- **Sampling.** Files over 64 MB are sampled by seeking to random byte offsets; smaller files get one
  streamed reservoir pass.
- **Excel.** python-calamine, one sheet in memory at a time (Excel's row limit caps it).
- **Parquet.** pyarrow: the first batch plus random row groups.
- **json/jsonl.** Streamed and flattened to `a.b` keys.
- **Header detection** scores the first 20 rows by how label-like they are, uniqueness, lexicon hits
  and contrast with the rows below. Handles title rows above the header, two-row headers (merged group
  cells) and no header (`column_N`).

Profiling a 2 GB / 24.6M-row CSV: 2.7 s, 390 MB peak RSS. Streaming every row (`iter_batches`, polars):
2.4 s, 690 MB anonymous memory (the rest of RSS is the memory-mapped file).

## Detectors

Each detector returns `{field_type: score}` per column, so any combination can be compared.

| Detector | Cost | Looks at |
|---|---|---|
| `header` | µs | multilingual synonyms (`data/header_lexicon.json`: en/ru/uk/zh/ar/fa/fr/es). Inflected tokens match (`отправителя` ~ `отправитель`), CJK synonyms match as substrings, leftover words name the **role** (`Телефон отправителя` → phone, sender). Text fields over numeric cells are discounted. |
| `validators` | ms per column | share of sampled cells passing a per-field check × the check's strength: pyselectors, checksum-valid national ids, gazetteer, dates in any order, epoch, coordinates, name/org/address heuristics, gender/currency/direction lexicons. Phones pick the best region per column (`transform.region_hint`). The same check gives the **fit rate** and failing cells shown in review. |
| `gliner` | model | `header: X \| values: a; b; c` against every field description (in-process or `PYTABULAR_GLINER_URL`) |
| `nerd` | model | share of cells that are one whole person/org/location span |
| `llm` | LLM call | pyprompt `columns` pack on a pipe-table preview, field types and verbs enum-locked. Returns roles and the row's relationships; the only detector that groups by itself. |

## Decision (`decide.propose()`)

1. `header` and `validators` always run.
2. Model detectors run in order, and only while some column is under `accept_threshold` (0.75).
3. The score is a weighted average over detectors with an opinion, plus a bonus when they agree.
4. A header claim for a **disprovable** field whose cells all fail validation is halved (a `phone`
   column of names).
5. Below `other_threshold` (0.3), a column is `other`.
6. Adjacent latitude/longitude columns are paired.

Every column keeps per-detector evidence. Columns, slots and edges a user set
(`decision_source = user`) are locked; `propose(sample, locked=...)` re-evaluates everything else around
them (retype a column as latitude and its neighbour becomes longitude, both joining a location slot).

## Field vocabulary

`data/field_types.json` has 58 types across person, organization, location (address parts,
latitude/longitude/pair/grid), selectors, time, edge attributes, keys and other. Each has a `use`:
`entity` attribute (or part), `edge_time`, `edge_attribute`, `key`, `text` or `ignore`.

- `needs_ontology: true` marks targets the ontology lacks today (person age/gender, organization
  registration number, geohash): typed and shown, not emitted.
- `person.occupation` is an **edge attribute**: it becomes `role` on `employed_by` / `member_of`, because
  a person can hold several roles over time.
- Usernames are not a field type: a username can be almost anything, so there's no pattern worth
  validating.

## Slots and edges

- Columns are grouped by role. Person and organization fields make actor slots, and selectors attach to
  the role's actor; a role with only selectors becomes selector endpoints. Location fields make a
  location slot. Several name columns in one role split into several slots.
- Edges: person → org `employed_by`; actor → location `located_in`; family roles `family_of`; between
  the sender and receiver roles, the LLM's verb if there is one, else a guess: `called` (duration),
  `paid` (amount), `messaged` (free text) or `interacted_with` (still only proposed, so not emitted).
- The date column becomes `date_observed`. Role/occupation columns go only onto employment edges;
  amount, duration, direction, count and category go onto the other edges.

## In Cipher

```bash
cipher map-tables --dataset-name <name>      # propose a mapping per layout
#   ... review + verify on /tables/{sha256} ...
cipher emit-tables --dataset-name <name>     # write verified layouts
cipher resolve-entities --dataset-name <name>
```

Nothing reaches the graph until an analyst verifies the mapping.

**Storage and lifecycle**

- **One mapping per layout.** One `table_mapping` row per (dataset, header fingerprint), with the
  mapping, a 300-row sample, `is_verified` and `verified_by`. One verify covers every file exported by
  the same system. Each file's sheet layouts (header rows, data start, encoding, fingerprint) live on
  `file.table_sheets`.
- **Lifecycle.** proposed → edited → **verified** (`is_verified` + `verified_by`, from the session) →
  emitted. Any edit clears verified. A model re-run never touches verified mappings;
  `map-tables --repropose` re-runs the detectors on unverified ones and keeps user-set parts.
- **`table` is a filetype group**, like `image`: csv, tsv, xlsx, xls, xlsb, ods and parquet. json/jsonl
  stay `document`. Text analytics leave `table` out by default (the mapping already covers what NER and
  selectors would find); add it with `--filetype-group table` to make spreadsheets text-searchable.

**Emit** (`cipher emit-tables`, `cipher.orchestration.extract_tables`)

- **Queue.** `EnrichmentType.TABLE_EXTRACTION`, keyed on the table filetypes. Files whose layout isn't
  verified yet stay queued.
- **Mentions.** Rows stream in batches. Identical slot records within a file collapse into one set of
  `structured_field` mentions: `field_path = table.<sheet>.<slot>` (so `resolve-entities` links names
  to their selectors), `extractor = "tabular"`, `context` "row N (+k more)". Names are composed from
  their parts; DOB is ISO, nationality an ISO country code.
- **Selectors** are validated by `resolve_cell`; failing cells are counted, never emitted. Selector
  entities are bulk get-or-created.
- **Coordinates** also become `location` points (`coordinate_mention`): one per dated row
  (`date_recorded`, `duration_seconds` from a duration column), so a call log or GPS export is a
  timeline; undated coordinates collapse into one point per distinct record.
- **Edges.** Comms verbs between selector endpoints (`called` / `messaged` / `paid` / `emailed`) go
  straight onto `entity_relationship`: `weight` = rows plus the observed date span, each file's share in
  `attributes.by_file`. Every other edge is one `mention_relationship` per distinct pair (rows,
  first/last date, amount total, role history), promoted to a candidate by resolution.
- **Re-emit is idempotent.** It first removes what the file's sheet wrote before (mentions, points, its
  `by_file` share of each edge), so weights never double. Entities that resolution created are left
  alone.
- **Resolution.** DOB and nationality from a name's own records feed `attribute_agreement` on both
  sides. A different DOB vetoes an automatic merge; a matching one counts as strong but still goes to
  review (the only automatic rule is an exact selector match).

**Review and API.** The review page is `/tables/{sha256}` ([docs/viewers.md](../../docs/viewers.md)
§3). API: `GET /tables/{sha256}`, `PUT /tables/mappings/{id}`, `POST /tables/mappings/{id}/verify`,
`GET /tables/field-types`, `GET /tables/verbs`, `GET /tables/mappings`. `PUT` re-evaluates on the
stored sample with header + validators only, so no model runs in the request path.

## Numbers

Synthetic tables, held-out seed (easier than real ones; add real files to `labels.yaml` before tuning):

| Detectors | Columns | Accuracy | Macro-F1 | ms/column |
|---|---|---|---|---|
| header | 1,108 | 0.81 | 0.89 | 8 |
| validators | 1,108 | 0.85 | 0.79 | 45 |
| **header + validators** (default) | 1,108 | **0.97** | 0.98 | 46 |
| header + validators (21-table run) | 168 | 0.99 | 0.99 | 48 |
| gliner (CPU, zero-shot) | 168 | 0.42 | 0.37 | 1,562 |
| llm (local Qwen3.8-27B) | 168 | 0.99 | 0.99 | 930 |
| header + validators + llm | 168 | 0.99 | 0.99 | 954 |

The cascade calls the LLM only when a column stays ambiguous: about as accurate alone but ~20× the cost,
and the only detector that reads roles on headerless or sender/receiver tables. GLiNER with 58 labels
calls almost everything `person.full_name`, so it stays out of the default.

**Not built:** a char-level (Sherlock/Sato-style) column classifier, worth training once `labels.yaml`
holds enough real columns; cross-table joins on key columns; one sampled summary chunk per table so a
table is findable by search without indexing every row; country-specific passport/plate parsing. pyselectors' `grouped` phone pattern accepts decimals like `37.2001`
(validation usually rejects them; pytabular guards decimals).
