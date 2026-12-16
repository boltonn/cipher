# Group kinds: integration notes

**Built** 2026-12-15. How it works: [entities.md §4 Groups](../entities.md).

## What it adds
Four kinds of group -- email group (alias, mailing list, distribution list, shared mailbox), chat group
(any app; `platform` says which), club, analyst set -- each its own Pydantic model that documents it and
checks it: what it needs to be created, and who can be a member (people, and for some kinds email
addresses, phones or handles). Members
carry a role (owner, admin, member). The ontology page shows the kinds, read from the models.

## Requires in the target
- The group entity type and `entity_group` detail table (`kind`, `key`, `platform`, `description`).
- `RELATIONSHIPS` / `validate_relationship` in `schemas/graph/ontology.py`, `member_of` and `has_selector`.
- `pyselectors.normalize.normalize_selector` (the API normalizes a group's own address or handle).
- `PostgresEntityRepository.get_or_create_selector`.

## Data model
`0104_group_kinds` (data only): `MAILING_LIST`, `DISTRIBUTION_LIST`, `SHARED_MAILBOX`, `EMAIL_ALIAS` →
`EMAIL_GROUP`; `BROADCAST_CHANNEL` → `CHAT_GROUP`. `GroupKind` is now `email_group`, `chat_group`, `club`,
`analyst_set`; the `kind` column stores enum names in VARCHAR(17).

## Files
- **schemas** `graph/ontology.py`: `GroupKind` and `GroupRole` moved here (vocabulary, next to `FamilyRole`);
  `validate_relationship(..., role=None)` allows `member_of` selector → group (never → organization) and
  checks the role via the new `role_enum_for` (into a group: `GroupRole`; into an organization: none);
  `OntologyGroupField`, `OntologyGroupKind`, `Ontology.group_kinds`; `member_of` description mentions
  selector members and roles. `RelationshipSpec.allowed_src` for `member_of` is unchanged on purpose:
  GLiNER builds relation heads from it, and widening it would let it predict "phone member of org".
- **schemas** `graph/group.py` (copy whole): `MemberTypes`; `EmailGroupCreate`, `ChatGroupCreate`,
  `ClubCreate`, `AnalystSetCreate` (each with `member_types`); `GROUP_MODELS`; `GroupCreate`
  (discriminated union, callable discriminator accepting any casing, no kind = analyst set);
  `DISTRIBUTION_LIST_PATTERN`, `check_member`, `group_kinds_reference`, `group_kind_label`, `with_article`. Re-imports `GroupKind`
  from `ontology.py`, so existing `from cipher.schemas.graph.group import GroupKind` keeps working.
- **datastores** `postgres/repositories/group.py`: `kind_of`, `check_member`; `create_group(request, *,
  reviewed_by, key, platform, selector_id)` adds the group's `has_selector` edge and only the members its
  kind takes.
- **orchestration** `mailing_lists.py`: writes and looks up `email_group`; the stale-list cleanup skips
  `dl-…` keys (`DISTRIBUTION_LIST_PATTERN`) so it never deletes distribution lists.
- **API** `routes/entities.py`: `POST /entities/groups` takes the union, normalizes an email group's
  address into its selector and key (a chat group's key is `chatId`), 409 on a duplicate key; `POST /entities/{id}/relationships` passes the role to `validate_relationship` (the
  route's own role check is gone) and calls `groups.check_member`; `GET /entities/ontology` adds
  `group_kinds_reference()`. `routes/graph.py` `PATCH /graph/relationships/{id}` calls
  `groups.check_member` on a type change and 404s on a missing end.
- **frontend** `features/entities/types.ts`: `GroupKind`, `GroupRole`, `OntologyGroupKind`,
  `Ontology.groupKinds`, kind-specific fields on `GroupCreatePayload`.
  `features/entities/components/ontology-reference.tsx`: a "Group kinds" section (`GroupKindCard`).
- **tests** `libs/cipher-schemas/tests/test_group_kinds.py`.
- **docs** `entities.md` §4, `ontology.md`, `glossary.md`.

## Order
1. Schemas (ontology.py, then group.py) and the tests, then migration `0104_group_kinds`.
2. Repository, then routes.
3. Frontend types and the ontology page.

## Check it works
- `uv run --no-sync pytest libs/cipher-schemas/tests/test_group_kinds.py`
- `GET /api/entities/ontology` → `groupKinds` lists four kinds; `emailGroup.fields` = `address` (required).
- `SELECT kind, count(*) FROM entity_group GROUP BY 1` shows only the four new names.
- On a throwaway dataset: `POST /api/entities/groups {"kind": "club", ...}` → 200;
  `{"kind": "chatGroup"}` without `platform` → 422; an email selector `memberOf` a club via
  `POST /api/entities/{selector}/relationships` → 422 "A club takes people as members, not an email address".

## Gotchas
- The kind check runs where edges are added in the API and in `create_group`. Pipeline steps that insert
  `member_of` rows directly (`mailing_lists.py`) are trusted to follow their kind's rules.
- A changed `member_of` description changes GLiNER's relation description text too.
