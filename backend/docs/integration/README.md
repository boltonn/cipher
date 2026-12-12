# Integration notes

One note per feature, written for an LLM (or a person) **porting the feature into another copy of
CIPHER that shares no git history** with this one. A feature doc (`docs/*.md`) says how the feature
works; an integration note says **what to copy, what to change, and in what order**, so the port
doesn't rely on diffs or commit ranges.

Write or update the note when a feature is built (or changes shape). A design that isn't built gets a
short note saying so and listing what its spec relies on.

## Format

```markdown
# <Feature>: integration notes

**Built** <date> (or **Design only**). How it works: [<feature doc>](../<doc>.md).

## What it adds
Two or three sentences: the user-visible change and the data it rests on.

## Requires in the target
Features, tables, services and conventions that must already exist (and what to do if they don't).

## Data model
Tables / columns / indexes added or changed, with the migration file each is in. Revision ids won't
match the target's chain: re-create each migration on the target's head, keeping its body.

## Files
Grouped by layer: schemas, datastores, pipelines/CLI, analytics, API, frontend, docs.
New files are copied whole; for changed files, say exactly what changed (function, field, route).

## Config, services, dependencies
Env vars, uv extras, model servers, ports.

## Order
Numbered steps that leave the target working after each one.

## Check it works
Commands, requests or screens that prove the port, with what you should see.

## Gotchas
Things that will silently go wrong.
```

## Notes

| Note | Status |
|---|---|
| [translation.md](translation.md) | built |
| [relationship-evidence.md](relationship-evidence.md) | built |
| [scale-architecture.md](scale-architecture.md) | design only |
| [entity-tables.md](entity-tables.md) | built |
| [vehicles-and-plates.md](vehicles-and-plates.md) | built |
| [identity-documents.md](identity-documents.md) | partly built (MRZ reader, Gemma pack, benchmark) |
| [chat-agent-tools.md](chat-agent-tools.md) | built |
| [file-range-serving.md](file-range-serving.md) | built |
| [fixes.md](fixes.md) | small fixes worth porting |
