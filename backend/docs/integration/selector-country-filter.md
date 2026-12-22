# Selector country and platform filters: integration notes

**Built** 2026-12-21. How it works: [ontology](../ontology.md) (selector `region_hint`, subtypes).

## What it adds
The Entities page filters selectors by country, by "country code: has / none" (phones written with or
without their country), and by platform (Instagram, Skype, Bitcoin, …). The table shows a selector's
country code next to its type badge. All of it rests on `selector.region_hint`, which pyselectors
already sets only when a value states its country (`+44 …`, never guessed), and `selector.selector_subtype`.

## Requires in the target
The selector table with `region_hint` and `selector_subtype`, the shared `CountrySelect`
(`features/locations/components/country-select.tsx`) and `SELECTOR_SUBTYPE_LABELS` / `selectorSubtypesOf`
in `features/entities/types.ts` (see the handle-platform row in [fixes](fixes.md)).

## Data model
None: no migration.

## Files
- schemas `graph/entity.py`: `Entity.region_hint`; `EntitySearchParameters.has_country`, and `country`
  now also matches a selector's `region_hint`.
- datastores `postgres/repositories/entity.py`: the four `select(EntityTable, SelectorTable.selector_type,
  SelectorTable.selector_subtype, …)` queries add `SelectorTable.region_hint`, read by `_entity_with_selector`;
  `list_entities` adds the selector arm to the `country` filter and a `has_country` filter (correlated
  EXISTS on organization / location / selector: `NOT IN` on a NULL `location_id` would match nothing).
- frontend `features/entities/types.ts`: `Entity.regionHint`, `EntitySearchParams.hasCountry`.
- frontend `features/entities/components/entity-search-filters.tsx`: for selectors, Platform (when the kind
  has subtypes), Country and Country code / Country known; the kind select uses `SELECTOR_TYPE_LABELS`.
- frontend `entity-browser.tsx`: passes `hasCountry`, clears it on a type change.
- frontend `entities-table.tsx`: the country code chip (name in a tooltip, `useCountryName`).
- Elasticsearch entity repository: not ported (it indexes no `region_hint`).

## Config, services, dependencies
None.

## Order
1. Schemas and repository. 2. Frontend types, filters, table. 3. Restart the API.

## Check it works
Entities → type Selector → kind Phone → Country code "No country code": only national numbers (`7135550142`),
no chip. "Has country code": `+1…` / `+44…` rows, each with its code chip. Country "United Kingdom": `+44…` only.
