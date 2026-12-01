# Tabular mapping

Spreadsheets and exports (csv/tsv, xlsx/xls/ods, parquet, json/jsonl) get a **table mapping** per
sheet: each column gets a **field type** that points into the ontology, typed columns are grouped into
per-row **slots** (an entity each), and **edges** between slots become relationships. An analyst edits
and verifies the mapping before anything is written.

How columns are read, typed and grouped (reader, detectors, decision rules, field vocabulary, accuracy)
is [`analytics/pytabular`](../analytics/pytabular/README.md). This doc covers the rest.

```bash
cipher map-tables --dataset-name <name>      # propose a mapping per layout
#   ... review + verify on /tables/{sha256} ...
cipher emit-tables --dataset-name <name>     # write verified layouts
cipher resolve-entities --dataset-name <name>
```

---

## 1. Storage and lifecycle

- **One mapping per layout.** One `table_mapping` row per (dataset, header fingerprint), with the
  mapping, a 300-row sample, `is_verified` and `verified_by`. One verify covers every file exported by
  the same system. Each file's sheet layouts (header rows, data start, encoding, fingerprint) live on
  `file.table_sheets`.
- **Who decided.** Column decisions, slots and edges carry `decision_source` (`model` | `user`). User
  ones are locked; re-evaluation runs on the stored sample, so feedback is instant.
- **Lifecycle.** proposed → edited → **verified** (`is_verified` + `verified_by`, from the session) →
  emitted. Any edit clears verified. A model re-run never touches verified mappings;
  `map-tables --repropose` re-runs the detectors on unverified ones and keeps user-set parts.
- **`table` is a filetype group**, like `image`: csv, tsv, xlsx, xls, xlsb, ods and parquet. json/jsonl
  stay `document`. Text analytics leave `table` out by default (the mapping already covers what NER and
  selectors would find); add it with `--filetype-group table` to make spreadsheets text-searchable.

## 2. Emit (`cipher emit-tables`, `extract_tables.py`)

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

## 3. Review (`/tables/{sha256}`)

The page is the table itself with the mapping drawn on it ([viewers.md](viewers.md)); reached from the
file viewer ("Open table") or the file page ("Table view"), `?datasetId=` when the same file is in
several datasets.

- **Entity bands over the headers**: each group of columns that makes one entity per row (`sender`,
  `receiver`, …) in that entity type's colour.
- **A type chip on every header**: dashed amber = model proposal not yet verified, entity colour = set
  by you or verified, ghost = `other`. A thin bar under each header shows the fit rate.
- **Clicking a chip** opens the mention-review style popover: a type search grouped by entity, the
  amber "Detected" evidence per detector, the fit rate with failing cells, and the role (which moves a
  column into another entity).
- **The toolbar**: relationship chips (`sender → Paid → receiver`; click to change the verb or switch it
  off; "+ Relationship"), "N files share this layout", and Verify.

API: `GET /tables/{sha256}`, `PUT /tables/mappings/{id}`, `POST /tables/mappings/{id}/verify`,
`GET /tables/field-types`, `GET /tables/verbs`, `GET /tables/mappings`. `PUT` re-evaluates on the
stored sample with header + validators only, so no model runs in the request path.

## 4. Not built

Cross-table joins on key columns; one sampled summary chunk per table so a table is findable by search
without indexing every row; country-specific passport/plate parsing.
