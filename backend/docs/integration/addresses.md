# Street addresses (2026-12-13)

## What it adds
- An offline parser for US-style street addresses (`cipher.places.address`): house number (or PO box),
  street with its USPS suffix, unit, city, state, ZIP; text before the number and after the ZIP is ignored.
  `same_address` treats two readings as one place when the house numbers match, the ZIPs or the city and state
  match, and the streets' first words don't differ (a licence's misread `QUILLFIELD RO … 19948` meets a letter's
  `Quillfield Hollow Rd … 19998`).
- **Address places**: `location` rows with `source = address`, `category = address`, no coordinates (columns
  now nullable), the parsed address in `attributes.address`, bridged to a `location` entity of the dataset.
- `lives_at` (person → location): an identity document's address is its holder's (edge); an address printed
  right under a person's name with only a line break between (a letter's address block, an envelope) is a
  suggestion (`entity_relationship_candidate`, method `address_block`).
- Resolution feature `shared_address`: strong (+3.0) when both people have a `lives_at` edge to one place,
  moderate (+2.0) when one side is a suggestion. `lives_at` neighbours no longer count for `co_mention_prior`.

- **2026-12-15: addresses outside the US** (`cipher.places.address_world`): Cyrillic (RU, UA, BY, KZ, BG, RS, MK),
  Arabic, Persian and Chinese addresses, and ones transliterated with two or more of `ul.` / `d.` / `kv.` / `g.`,
  parse by each country's own markers (house `д.` / `буд.` / `бр.` / `бл.` / `پلاک` / `مبنى` / `号`; unit `кв.` / `ап.` /
  `واحد` / `室`; street before or after its type word; PO boxes `а/я` / `ص.ب` / `صندوق پستی`) and postcode shape, so
  part order doesn't matter. Digits are normalized (Persian, Arabic-Indic, full-width), country comes from the
  script and the country's own letters/words (None when plain Cyrillic could be Russia, Belarus or Kazakhstan).
  `ParsedAddress.street_line` puts a non-Latin street before its number. Formats: `analytics/nerd/address-formats.md`.

## Files
- New: `libs/cipher-places/src/cipher/places/address.py`, `address_world.py` (12-15), `tests/test_address.py`;
  `libs/cipher-orchestration/src/cipher/orchestration/address_links.py` (`link_addresses`, `AddressPlaces`),
  `tests/test_address_links.py`; migration `0093_location_optional_coords`.
- Changed: `schemas/graph/location.py` (latitude/longitude optional), `schemas/graph/ontology.py`
  (`LocationSource.ADDRESS`, `RelationshipType.LIVES_AT` spec/example/label), `schemas/graph/entity_relationship.py`
  (`RelationshipCandidateMethod.ADDRESS_BLOCK`), `tables/location.py`, `repositories/location.py` (no geom without
  coordinates; observed points need a geom), `orchestration/resolution.py` (links step `addresses`, after
  `birth_dates_swapped`), `orchestration/resolve_entities.py` (`_HOME_ADDRESSES_SQL`, `_CandDetail.addresses`),
  `orchestration/entity_resolution.py` (`_f_shared_address`), `schemas/graph/entity_resolution.py` weights.
- Frontend: `features/entities/types.ts` (`livesAt`; location detail `address`/`city`, was a stale `addressText`
  so addresses never showed), `features/graph/lib/relationship-layers.ts`, `entity-relationships.tsx`
  (suggestion phrasing), `lib/resolution-features.ts` (`sharedAddress`), `app/(app)/entities/[id]/page.tsx`,
  `components/edit-entity-dialog.tsx`.

## Order
Migration, then `resolve-entities` (the links step builds address places and links). The links step runs after
entity scoring, so the evidence counts from the next run; after the first run use `resolve-entities --full` once.

## Check it works
On rag: 10,981 of 26,685 address mentions parse into 1,253 address places (most failures are NER fragments
without a house number); 8 document addresses linked, 27 address-block suggestions. A person on a licence and a
same-named person in letters sent to that address score `shared_address`.

## Gotchas
- Non-US addresses don't parse yet (no house number + ZIP/city pattern); they stay as unlinked mentions.
- Alembic's `version_num` is `varchar(32)`: revision ids longer than that fail at upgrade.
