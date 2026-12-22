# CIPHER

CIPHER is a project to help a user triage an unknown set of data into defined schemas for search with AI/ML enhancement. 

## No real PII in code

Never copy a real name, email address, phone number, street address, employer, building or other identifier from
the actual data (or the user's own details) into code, tests, docstrings, comments, docs, UI copy or examples. Use
a fake that keeps the shape the code cares about (same length when offsets matter, same nickname pairing / address
spelling when name matching is under test) but is clearly different from the real one -- not a sound-alike or
one-letter swap (e.g. `Greg Wexley <gwexley04@gmail.com>`, `555-01xx` phone numbers). Check every fake is absent
from the dev database (person `mention.normalized_value` / `entity.display_name`, email selectors). If you can't
tell whether a name is real, look it up in Postgres or assume it is real. Public figures and public corpora (Enron,
paper authors, the ICAO passport specimen) are fine. Tests that run against a live dataset take names from the data
at run time, never hardcoded. Machine paths (`/home/<user>/...`) are config, not this rule.



## Python backend (backend/)

This is a UV workspace monorepo for a AI/ML based data triage platform.

### Workspace layout

```bash
analytics/     # ML analytics services (each independently deployable)
  clir/        # Multilingual text embedding (Jina model)
  filetyper/   # File type detection (Google Magika + heuristics)
  pykreuzberg/ # Rust-based text extraction & OCR
  pyparse/     # Email/document parsing (eml, msg, vcf, docx, prd, etc.)
  setfitcv/    # Image embedding and classification via CLIP
api/           # FastAPI REST API (entry: cipher-serve)
scripts/       # dev scripts; benchmarks/ = evals and timing runs (analytic-specific scripts live in analytics/<name>/scripts)
libs/
  cipher-orchestration/ # Pipeline steps applying analytics to data into the datastores, the `cipher` CLI and workers
  cipher-datastores/    # DB layer: PostgreSQL (pgvector) + Elasticsearch
  cipher-schemas/       # Pydantic v2 models shared across all services
  cipher-utils/         # FastAPI, AWS, or other general utilities applicable to backend or multiple services
  cipher-names/         # Multilingual personal-name normalization and comparison for entity resolution
  cipher-places/        # Offline multilingual gazetteer for location resolution
```

### Design Principles / Preferences

* Everything is typed
  * fix every type error you come across (`uv run --no-sync ty check <paths>` in backend/, `tsc --noEmit` in frontend/), including ones that predate your change in files you touch or check -- don't report them as pre-existing, and don't wait to be asked
* Pydantic first particularly where validation is required
  * datetime fields should start with date_
  * use default= instead of something implicit like None
  * use str over UUID types for IDs
* the majority of time prefer keyword arguments in function use
* Google doc strings
* minimal comments (prefer well named variables and functions)
* leverage core packages as much as possible for seperation of concerns
* python 3.12 syntax to lowercase list, use | instead of Optional, etc.
* each feature should be able to used as a stand-alone (ie. fastapi analytic services)
* orchestration can be standalone scripts that are easy to use until an orchestation architecture is designed from the ground up
* consistent terminology between schemas, tables, etc. with the frontend where appropriate besides casing
* API casing: the backend accepts camelCase **or** snake_case for query params, JSON bodies and enum values (shared `BaseModel` has `populate_by_name`; `QueryCaseMiddleware` mirrors query keys) and always serializes camelCase keys **and** enum values -- enums subclass `StrEnum` from `cipher.schemas._base.base` (snake in storage, camel on the wire), open vocabularies use `EnumStr`, free-form dicts go through `camelize_keys`; give plain `Query()`/`Form()` params a camelCase `alias=`
* who-did-it fields (`reviewed_by`, `user_id`) come from the authenticated user (`CurrentUserDep`), never the request body
* if you need to test a new feature with fake data always create a new dataset and name appropriately
* keep code brief

## Frontend (frontend/)

This a NextJS for triaging the data.

### Workspace layout

```bash
app/  # NextJS app layout with pages
components/  # Core components used across the app
features/    # feature based layout where everything aligns with a specific view or schema (commonly aligns with core package schema)
  datasets/     # Dataset (ie. example of a feature)
    components/    # Dataset specific components
        dataset-create-form.tsx
        datasets-table.tsx
    hooks/
        use-create-datasets.ts   # Wraps React Query logic (fetch/mutation) in custom hook
    api.ts     # fetching logic / endpoint from the backend
    types.ts   # dataset specific types that again match to core schemas 
  emails/
  images/
hooks/      # common hooks
lib/        # common utils and api client logic for axios
provider/   # common providers at the app level
types/      # common schemas
```


### Tech Stack

* NextJS / React
* React Query
* ShadCN
* TailwindCSS v4
* AI SDK
* Typescript
* Zod
* TanStack Virtual (especially for tables)

### Design Principles / Preferences

* prefer client-side fetching and management
* useEffect is anti-pattern
* prefer typescript objects that align with pydantic schemas (but camelCase), rather than many pieces of useState, especially for things like filters
* keep most data out of the URL unless its an ID specific page
* search / filter text inputs commit on Enter (and blur), never on every keystroke -- use the shared `SearchInput` (`components/search-input.tsx`), no debounced-refetch-as-you-type
* never rely on native HTML autocomplete / `datalist` for suggestion-driven fields (browser autofill covers the menu); use the `Autocomplete` primitive (`components/ui/autocomplete.tsx`) -- cmdk + portaled popover, free-text value, opts out of autofill
* never use sliders (they refetch on every nudge and can't be set precisely); numbers use the shared `NumberStepper` (`components/ui/number-stepper.tsx`) -- −/+ batched, typeable, bounds enforced (buttons disable at the bound, out-of-range input refused/flagged) -- or a small choice like Few/Some/Many
* a filter pill opens straight onto its choices: a picker inside a `FilterPill` popover shows its search and list in place (`InFilterPopover` in `components/filter-group.tsx` makes `EntityPicker` inline automatically) -- never a second field to click
* never change the mouse cursor for hints (no `cursor-help` / question-mark cursor); a tooltip or dotted underline is enough
* Annotation for AI/ML should be a first-class citizen but should be denoted with a specific color
* consistent terminology with the backend where appropriate with the exception of casing per above
* only ever send camelCase to the backend (params and bodies) and never send a reviewer/user id -- the backend takes it from the session
* support both paginated and infinite scroll for most things