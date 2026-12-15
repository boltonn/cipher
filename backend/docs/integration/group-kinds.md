# Group kinds with their own rules: integration notes

**Design only**, nothing built. The spec is [proposals/group-kinds.md](../proposals/group-kinds.md);
port that doc as is.

## What the design relies on in this codebase

| Relies on | Where here |
|---|---|
| Group entity type + detail table | `EntityType.GROUP`, `GroupKind` (`schemas/graph/group.py`, includes `club`), `entity_group` (mig 0062, `kind` VARCHAR(17)) |
| Relationship registry + single check | `RELATIONSHIPS` and `validate_relationship` in `schemas/graph/ontology.py` |
| `member_of` into groups, `has_selector` out of them | `RELATIONSHIPS[MEMBER_OF].allowed_dst`, `RELATIONSHIPS[HAS_SELECTOR].allowed_src` |
| Roles as edge attributes | `RELATIONSHIP_ROLE_ENUM` (today only `family_of`) |
| Group producers | `cipher.orchestration.mailing_lists` (mailing and distribution lists), `POST /entities/groups` (analyst sets) |
