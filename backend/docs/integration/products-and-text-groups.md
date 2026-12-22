# Products and groups labelled in text: integration notes

**Built** 2026-12-21. How it works: [ontology.md](../ontology.md) (types table, groups), [glossary.md](../glossary.md) (**product**, **group**).

## What it adds
A `product` entity type (a named offering beyond its maker's own name: "Google Cloud"), and group and
product labels for text. Analysts label them in the in-text label menu (keys `4` group, `5` product) or the
mention popover; NER spans `product.name` / `group.name` are kept. `resolve-entities` links each product or
group name to one entity of that type, creating it when missing; a group made this way is a `club`.

## Requires in the target
The entities layer (entity / mention / name keys), group kinds ([group-kinds.md](group-kinds.md)), the
in-text label menu (`mention-chip.tsx`, `entity-mention-popover.tsx`) and the Verify retype menu.

## Data model
None. `entity.entity_type` and `mention.entity_type` are non-native enums (VARCHAR names), so `PRODUCT`
needs no migration. A product has no detail row. A group from text gets an `entity_group` row with
`kind = CLUB` and `key = entity.id`.

## Files
- **schemas** `graph/ontology.py`: `EntityType.PRODUCT`; `ONTOLOGY[PRODUCT]` (`mention_attributes={"name"}` --
  required, `mention_target` returns None without it); `ENTITY_EXAMPLES[PRODUCT]`; `LABEL_TO_MENTION_TARGET`
  `product` and `group`; `RESOLUTION_BY_TYPE_ATTR` `(PRODUCT|GROUP, "name") -> BY_NAME_MATCH`; GROUP
  docstring/`found_by` mention named teams/clubs/committees. `graph/group.py`: `ClubCreate` docstring (any
  named group of people).
- **datastores** `repositories/entity.py`: `create_entity` adds the club `GroupTable` row for a GROUP made
  without detail; `retype_entity` accepts `_RETYPE_TARGETS` (person, organization, product, group, location),
  deleting / adding the group row when leaving / becoming a group.
- **orchestration** `extract_entities.py`: `_PERSISTED_TYPES` includes PRODUCT and GROUP.
  `resolve_entities.py`: `_NAMED_THING_TYPES`, `_resolve_named_things()` (one entity per type + name key,
  matched on `display_name_normalized` within `resolvable_in`), called before the counts step; its
  `product_*` / `group_*` counts join the step's result.
- **frontend** `features/entities/types.ts` `ENTITY_TYPES` + `product`; `entity-type-meta.tsx` product meta
  (fuchsia, `Package`); `features/graph/lib/node-glyphs.ts` `ENTITY_ICON.product`; `ontology-reference.tsx`
  `ENTITY_SCHEMA.product`; `mention-chip.tsx` `NAME_LABELS` group `4`, product `5`;
  `entity-mention-popover.tsx` `NAME_TYPES` group / product; `entity-verify-list.tsx` `RETYPE_TARGETS`.
- **tests** `test_extract_entities.py`: `test_to_mention_keeps_products_and_groups`; the unknown-label case
  now uses `date`.
- **docs** `ontology.md` (types table, `club`), `glossary.md` (**product**, **group**).

## Config, services, dependencies
None.

## Order
1. Schemas, then datastores and orchestration (all import-safe on their own).
2. Frontend (every `Record<EntityType, …>` map must get `product` or `tsc` fails).
3. Re-run `resolve-entities` on a dataset to link existing product / group labels.

## Check it works
- Label "Chess Club" in a text with `4` and "Google Cloud" with `5`; run `cipher resolve-entities --dataset-name <d>`:
  the counts include `group_entities_created` / `product_entities_created`; the group shows on group pages as a club.
- `uv run pytest libs/cipher-orchestration/tests/test_extract_entities.py`.

## Gotchas
- Products and groups skip person/organization scoring: same type + same name key = same entity.
- `_EXTERNAL_TYPE_ALIASES` still maps a bare `group` token from other NER models to organization; the
  schema label `group.name` reaches GROUP because `EntityType("group")` is tried first.
- The NER model only emits `product.name` / `group.name` once trained with them (nerd round 10).
