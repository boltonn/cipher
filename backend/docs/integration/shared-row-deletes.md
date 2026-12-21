# Shared-row deletes: integration notes

**Built** 2026-12-21. How it works: [access control, Removing](../access-control.md).

## What it adds
Rows that several datasets share (`dataset_ids`) are never deleted out from under a dataset. A user's delete
removes the row only when every dataset holding it is one they are a member of; otherwise the row just loses
their datasets. A per-dataset reset deletes what only that dataset holds and takes the dataset off the rest.
Deleting a dataset no longer wipes the search chunks of texts another dataset also holds.

## Requires in the target
Shared content and shared identifiers (`dataset_ids` arrays on entity, entity_relationship, event, location,
image, chunk, mention), the `cipher_dataset_detach` trigger, and request scoping (`postgres/scope.py`:
`current_scope()` with `writable` datasets for non-admins, `None` for admins and pipelines).

## Data model
None. No migration.

## Files
- datastores, new `postgres/shared_rows.py`: `Removed` (deleted / detached ids), `delete_or_detach` (a user's
  delete under `current_scope()`; a detached entity also takes its edges off those datasets and unresolves its
  mentions found only there), `detach_entities`, `delete_or_detach_dataset` (per-dataset reset).
- datastores, changed:
  - `repositories/entity.py`: `delete_entity` and `remove_event` return `Removed`, and tags go only for deleted
    rows. `delete_nonmanual_by_dataset_id` also takes the dataset off shared non-manual entities with no
    mention left there, and returns `entities_detached`.
  - `repositories/person.py`: `delete_person` returns `Removed`; faces are released only for deleted people.
  - `repositories/graph.py`: `delete_relationship` and `delete_relationship_by_id` go through `delete_or_detach`.
  - `repositories/location.py`: `delete_location` goes through `delete_or_detach`.
  - `repositories/event.py`: `delete_events` detaches shared events and their graph nodes, and the negative file
    label applies only to deleted events. `delete_extracted_by_dataset_id` uses `delete_or_detach_dataset`.
  - `repositories/image.py`: `delete_image` under a scope requires `dataset_ids <@ writable`.
  - Chunks: `base/retrieval.py` and postgres + ES `repositories/chunk_retrieval.py` add `detach_dataset` and
    `delete_text_chunks`. `delete_by_dataset_id` now deletes only chunks whose `dataset_ids` is exactly the
    dataset.
- orchestration:
  - `reset_entities.py`: adds the `entities_detached` count.
  - `extract_signatures.py`: the reset deletes only mentions and relations the dataset alone holds, and
    `claim` skips texts that already have signature mentions (`already_read`), so nothing is written twice.
  - `read_identity_documents.py`: the rebuild deletes only the dataset's own inferred edges and orphaned
    entities and takes it off shared ones.
  - `cli.py`: `reset-text --all-datasets`.
- api routes:
  - `entities.py` `DELETE /entities/{id}`: returns `detached`; comments are purged only when the entity was
    deleted.
  - `persons.py`, `events.py` (`/{id}/graph`): purge comments only on a real delete.
  - `images.py` `DELETE /images/{id}`: 403 when another dataset holds the image.
- frontend: `features/entities/api.ts` delete response type gains `detached`.
- scripts: `seed_org_chart_demo.py` uses `dataset_ids` and `delete_or_detach_dataset`.
- tests: `libs/cipher-datastores/tests/test_shared_row_deletes.py`.

## Order
1. Copy `shared_rows.py`, then change the repositories, then the routes, the orchestration and the CLI.
2. Port the chunk-repository methods for both backends together, since the base class's abstract methods
   require both.

## Check it works
- `pytest libs/cipher-datastores/tests/test_shared_row_deletes.py`
- As a member of only dataset A, delete an entity that A and B share: the response has `detached: true` and
  the entity's `dataset_ids` is `[B]`.
