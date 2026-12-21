# Cipher docs

Each topic lives in exactly one file. Words mean what [glossary.md](glossary.md) says they mean; if a doc
and the code disagree, one of them is a bug.

## Run it

| Doc | For |
|---|---|
| [running-analytics.md](running-analytics.md) | The runbook: services to start and `cipher` commands in order, OCR engine choice, redo recipes |
| [pipeline.md](pipeline.md) | How the pipeline works: stages, dependencies, estimates, run plans and workers, local vs S3 files, files inside archives and emails, correcting data after a run, adding an enrichment |
| [cli.md](cli.md) | Every `cipher` command |

## How it works

| Doc | Covers |
|---|---|
| [entities.md](entities.md) | The knowledge graph: entities, selectors, mentions, relationships, groups and graph analytics, events, faces and persons, extractors, email signatures |
| [entity-resolution.md](entity-resolution.md) | How names become entities: name keys, scoring, the Verify and Resolve review |
| [search.md](search.md) | Chunks, keyword / semantic / hybrid ranking with entity and graph filters, Postgres extensions, the `/search` page, dataset profile, search records |
| [chat-agent.md](chat-agent.md) | The chat assistant: tools, check-ins, relevance judgments |
| [viewers.md](viewers.md) | The app's viewers and what each is for: files, email and conversations, tables (column-mapping review), images and faces, entities, map, calendar, graph; adding a viewer |
| [datastores.md](datastores.md) | Postgres as source of truth; the Elasticsearch and Neo4j read models; vectors |
| [access-control.md](access-control.md) | Dataset membership, row-level security, decks |

## Reference

| Doc | |
|---|---|
| [glossary.md](glossary.md) | The canonical vocabulary |
| [ontology.md](ontology.md) | Entity types, selector types, relationship types, extractor labels |

**What a single analytic does on its own** (inputs and outputs, engines, algorithm, limits, speed,
install) is in its package README: `analytics/*/README.md` (for example
[pyarchive](../analytics/pyarchive/README.md), [pygraph](../analytics/pygraph/README.md),
[pytabular](../analytics/pytabular/README.md) (spreadsheets → reviewed mappings → mentions and edges), [pyocr](../analytics/pyocr/README.md),
[pyprompt](../analytics/pyprompt/README.md), [pyalpr](../analytics/pyalpr/README.md)) and `libs/*/README.md`. These docs cover how features work
across the pipeline, database, API and app. Setup and configuration are in the
[repository README](../../README.md).

## Proposals (not built)

| Doc | |
|---|---|
| [proposals/translation.md](proposals/translation.md) | Translating files with their structure intact, and search results on the fly |
| [proposals/scale-architecture.md](proposals/scale-architecture.md) | AWS/EKS streaming pipeline, SQS queues, datastore metrics and resource sizing for 100M+ files |
| [proposals/dataset-partitioning.md](proposals/dataset-partitioning.md) | Hash-partitioning dataset tables for multi-million-file corpora |
| [proposals/my-workspace-ideas.md](proposals/my-workspace-ideas.md) | Backlog for the personal `/me` page |
| [proposals/relevance-judgments.md](proposals/relevance-judgments.md) | Storing chat relevance marks as search training data |
| [proposals/knowledge-model.md](proposals/knowledge-model.md) | Relationship evidence, attribute conflicts, events as entities, controlled vocabularies |
| [proposals/entity-tables.md](proposals/entity-tables.md) | One record per thing (built; kept for the reasoning and what's left) |
| [emblems.md](emblems.md) | Logos, crests and seals: found among images, named by OCR, assigned to organizations and clubs |
| [proposals/emblems.md](proposals/emblems.md) | Logos, crests and insignia of organizations and clubs, from images and documents (design) |

## Integration notes

[integration/](integration/README.md): one note per feature for porting it into another copy of
CIPHER with no shared git history: what to copy, what changes, migrations, order, checks. Written
when a feature is built.

**Writing docs here:** describe how things work now. Decision history belongs in git, not in the doc. A
short "why it's built this way" is fine where a choice isn't obvious. A package's internals go in its
README; a feature that crosses pipeline, database, API and app goes here. Unbuilt designs go in
`proposals/`. Keep one summary table of measurements per doc.
