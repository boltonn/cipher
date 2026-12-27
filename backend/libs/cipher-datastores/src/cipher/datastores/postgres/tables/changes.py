"""The column on each table that records when a row last changed, kept current by a trigger.

Read models (`cipher sync-search`) re-project rows changed since their last sync, so every table they
read needs a change time that no write path can forget: ORM flushes, Core `update()`, raw SQL and
upserts all go through the `cipher_touch` trigger. See docs/datastores.md §2.
"""

from dataclasses import dataclass

from sqlalchemy import DDL, MetaData, event, text

CHANGE_COLUMNS: dict[str, str] = {
    "comment": "date_updated",
    "chunk": "date_updated",
    "dataset": "date_updated",
    "dataset_profile": "date_computed",
    "enrichment": "date_updated",
    "entity": "date_updated",
    "entity_graph_metric": "date_updated",
    "entity_group": "date_updated",
    "entity_match": "date_updated",
    "entity_relationship": "date_updated",
    "entity_relationship_candidate": "date_updated",
    "event": "date_updated",
    "event_participant": "date_updated",
    "event_place": "date_updated",
    "extracted_text": "date_last_updated",
    "emblem": "date_updated",
    "emblem_match": "date_updated",
    "face": "date_updated",
    "face_match": "date_updated",
    "file": "date_updated",
    "identity_document": "date_updated",
    "image": "date_updated",
    "location": "date_updated",
    "mention": "date_updated",
    "mention_relationship": "date_updated",
    "organization": "date_updated",
    "person": "date_updated",
    "vehicle": "date_updated",
    "search": "date_updated",
    "selector": "date_updated",
    "table_mapping": "date_updated",
    "tag": "date_updated",
    "user": "date_updated",
}

TOUCH_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_touch() RETURNS trigger AS $$
BEGIN
    NEW := jsonb_populate_record(NEW, jsonb_build_object(TG_ARGV[0], clock_timestamp()));
    RETURN NEW;
END
$$ LANGUAGE plpgsql
"""


def touch_trigger_sql(table: str, column: str) -> list[str]:
    """Statements (re)creating the change trigger on `table`."""
    return [
        f'DROP TRIGGER IF EXISTS cipher_touch ON "{table}"',
        f"CREATE TRIGGER cipher_touch BEFORE UPDATE ON \"{table}\" FOR EACH ROW EXECUTE FUNCTION cipher_touch('{column}')",
    ]


@dataclass(frozen=True)
class ParentTouch:
    """When `child` rows are deleted (or `column` moves to another parent), mark their `parent` rows changed.

    A read-model document built from a parent (an entity's evidence counts, an event's participants)
    otherwise never hears that a child row is gone: the deleted row has no change time left to find.
    """

    child: str
    column: str
    parent: str
    key: str = "id"
    on_update: bool = False
    on_insert: bool = False
    """Also on insert: for a child table with no change column of its own (memberships)."""

    @property
    def name(self) -> str:
        """The trigger name (unique per child table)."""
        return f"cipher_touch_{self.parent}_by_{self.column}"


PARENT_TOUCHES: tuple[ParentTouch, ...] = (
    ParentTouch("mention", "entity_id", "entity", on_update=True),
    ParentTouch("mention", "chunk_id", "chunk", on_update=True),
    ParentTouch("selector", "entity_id", "entity"),
    ParentTouch("organization", "entity_id", "entity"),
    ParentTouch("vehicle", "entity_id", "entity"),
    ParentTouch("entity_relationship", "src_entity_id", "entity"),
    ParentTouch("entity_relationship", "dst_entity_id", "entity"),
    ParentTouch("entity_match", "entity_id", "entity", on_update=True),
    ParentTouch("entity_match", "provisional_entity_id", "entity"),
    ParentTouch("chunk", "text_id", "extracted_text"),
    ParentTouch("file", "parent_id", "file"),
    ParentTouch("file", "sha256", "image"),
    ParentTouch("file", "sha256", "face", key="image_id"),
    ParentTouch("file", "dataset_id", "dataset"),
    ParentTouch("file", "dataset_id", "table_mapping", key="dataset_id"),
    ParentTouch("enrichment", "enrichable_id", "file"),
    ParentTouch("tag", "target_id", "image"),
    ParentTouch("face_match", "face_id", "face"),
    ParentTouch("face", "person_id", "person", on_update=True),
    ParentTouch("event_participant", "event_id", "event"),
    ParentTouch("event_place", "event_id", "event"),
    ParentTouch("mention_relationship", "text_id", "extracted_text"),
    ParentTouch("user_dataset_access", "user_id", "user", on_insert=True),
    ParentTouch("user_dataset_access", "dataset_id", "dataset", on_insert=True),
)

TOUCH_PARENTS_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_touch_parents() RETURNS trigger AS $$
BEGIN
    -- SKIP LOCKED: a parent another transaction holds is being changed by it, so it gets a new time anyway,
    -- and waiting for it would deadlock parallel pipeline workers.
    EXECUTE format(
        'UPDATE %1$I SET %2$I = clock_timestamp() WHERE ctid IN ('
        'SELECT ctid FROM %1$I WHERE %3$I IN (SELECT %4$I FROM cipher_old) ORDER BY %3$I FOR UPDATE SKIP LOCKED)',
        TG_ARGV[0], TG_ARGV[1], TG_ARGV[2], TG_ARGV[3]
    );
    RETURN NULL;
END
$$ LANGUAGE plpgsql
"""

# An update marks the old parent only when the column really moved: an update that leaves it alone (resolution
# setting a mention's entity_id) would otherwise rewrite every parent row -- a chunk rewrite touches 20+ indexes.
TOUCH_MOVED_PARENTS_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_touch_moved_parents() RETURNS trigger AS $$
BEGIN
    EXECUTE format(
        'UPDATE %1$I SET %2$I = clock_timestamp() WHERE ctid IN ('
        'SELECT ctid FROM %1$I WHERE %3$I IN ('
        'SELECT o.%4$I FROM cipher_old o JOIN cipher_new n ON n.id = o.id WHERE o.%4$I IS DISTINCT FROM n.%4$I'
        ') ORDER BY %3$I FOR UPDATE SKIP LOCKED)',
        TG_ARGV[0], TG_ARGV[1], TG_ARGV[2], TG_ARGV[3]
    );
    RETURN NULL;
END
$$ LANGUAGE plpgsql
"""

TOUCH_NAME_GROUP_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_touch_name_group() RETURNS trigger AS $$
DECLARE
    gone record;
BEGIN
    -- A name group has no row of its own: mark one remaining unresolved mention of each group changed.
    -- `= ANY`, not `@>`: the GIN index on dataset_ids matches every unresolved mention of a large dataset.
    FOR gone IN
        SELECT DISTINCT d AS dataset_id, normalized_value FROM cipher_old, unnest(dataset_ids) d
        WHERE entity_id IS NULL AND normalized_value IS NOT NULL
    LOOP
        UPDATE mention SET date_updated = clock_timestamp() WHERE ctid = (
            SELECT ctid FROM mention
            WHERE gone.dataset_id = ANY(dataset_ids) AND normalized_value = gone.normalized_value AND entity_id IS NULL
            LIMIT 1 FOR UPDATE SKIP LOCKED
        );
    END LOOP;
    RETURN NULL;
END
$$ LANGUAGE plpgsql
"""


def parent_touch_sql(touch: ParentTouch) -> list[str]:
    """Statements (re)creating the triggers for one `ParentTouch`."""
    change_column = CHANGE_COLUMNS[touch.parent]
    arguments = f"'{touch.parent}', '{change_column}', '{touch.key}', '{touch.column}'"
    statements = [
        f'DROP TRIGGER IF EXISTS {touch.name} ON "{touch.child}"',
        f'CREATE TRIGGER {touch.name} AFTER DELETE ON "{touch.child}" REFERENCING OLD TABLE AS cipher_old '
        f"FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_parents({arguments})",
    ]
    if touch.on_insert:
        statements += [
            f'DROP TRIGGER IF EXISTS {touch.name}_added ON "{touch.child}"',
            f'CREATE TRIGGER {touch.name}_added AFTER INSERT ON "{touch.child}" REFERENCING NEW TABLE AS cipher_old '
            f"FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_parents({arguments})",
        ]
    if touch.on_update:
        statements += [
            f'DROP TRIGGER IF EXISTS {touch.name}_moved ON "{touch.child}"',
            f'CREATE TRIGGER {touch.name}_moved AFTER UPDATE ON "{touch.child}" '
            "REFERENCING OLD TABLE AS cipher_old NEW TABLE AS cipher_new "
            f"FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_moved_parents({arguments})",
        ]
    return statements


NAME_GROUP_TOUCH_SQL = [
    'DROP TRIGGER IF EXISTS cipher_touch_name_group ON "mention"',
    'CREATE TRIGGER cipher_touch_name_group AFTER DELETE ON "mention" REFERENCING OLD TABLE AS cipher_old '
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_name_group()",
]


# `name_group` (the Resolve queue counted ahead of time): mark the names a mention write touches stale.

NAME_GROUP_STALE_FUNCTIONS = [
    """
CREATE OR REPLACE FUNCTION cipher_name_group_mark(keys jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    INSERT INTO name_group (dataset_id, normalized_value, is_stale, date_mentions_changed)
    SELECT DISTINCT k->>0, k->>1, true, clock_timestamp() FROM jsonb_array_elements(keys) k
    WHERE EXISTS (SELECT 1 FROM dataset d WHERE d.id = k->>0)  -- a dataset being deleted takes its names with it
    ON CONFLICT (dataset_id, normalized_value)
    DO UPDATE SET is_stale = true, date_mentions_changed = clock_timestamp();
END
$$
""",
    """
CREATE OR REPLACE FUNCTION cipher_name_group_stale() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE keys jsonb;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT jsonb_agg(DISTINCT jsonb_build_array(d, normalized_value)) INTO keys FROM cipher_new, unnest(dataset_ids) d
        WHERE entity_attribute = 'name' AND normalized_value IS NOT NULL;
    ELSIF TG_OP = 'DELETE' THEN
        SELECT jsonb_agg(DISTINCT jsonb_build_array(d, normalized_value)) INTO keys FROM cipher_old, unnest(dataset_ids) d
        WHERE entity_attribute = 'name' AND normalized_value IS NOT NULL;
    ELSE
        SELECT jsonb_agg(DISTINCT k) INTO keys FROM (
            SELECT jsonb_build_array(d, x.normalized_value) AS k
            FROM cipher_new n JOIN cipher_old o USING (id),
                LATERAL (VALUES (n.dataset_ids, n.normalized_value, n.entity_attribute),
                                (o.dataset_ids, o.normalized_value, o.entity_attribute)) x(dataset_ids, normalized_value, entity_attribute),
                unnest(x.dataset_ids) d
            WHERE x.entity_attribute = 'name' AND x.normalized_value IS NOT NULL
              AND (n.entity_id IS DISTINCT FROM o.entity_id OR n.normalized_value IS DISTINCT FROM o.normalized_value
                   OR n.entity_attribute IS DISTINCT FROM o.entity_attribute OR n.dataset_ids IS DISTINCT FROM o.dataset_ids
                   OR n.surface_text IS DISTINCT FROM o.surface_text OR n.context IS DISTINCT FROM o.context
                   OR n.field_path IS DISTINCT FROM o.field_path OR n.file_id IS DISTINCT FROM o.file_id)
        ) changed;
    END IF;
    IF keys IS NOT NULL THEN
        PERFORM cipher_name_group_mark(keys);
    END IF;
    RETURN NULL;
END
$$
""",
]

NAME_GROUP_STALE_TRIGGERS = [
    "DROP TRIGGER IF EXISTS cipher_name_group_insert ON mention",
    "DROP TRIGGER IF EXISTS cipher_name_group_update ON mention",
    "DROP TRIGGER IF EXISTS cipher_name_group_delete ON mention",
    "CREATE TRIGGER cipher_name_group_insert AFTER INSERT ON mention REFERENCING NEW TABLE AS cipher_new "
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_name_group_stale()",
    "CREATE TRIGGER cipher_name_group_update AFTER UPDATE ON mention "
    "REFERENCING OLD TABLE AS cipher_old NEW TABLE AS cipher_new FOR EACH STATEMENT EXECUTE FUNCTION cipher_name_group_stale()",
    "CREATE TRIGGER cipher_name_group_delete AFTER DELETE ON mention REFERENCING OLD TABLE AS cipher_old "
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_name_group_stale()",
]

ENTITY_EVIDENCE_STALE_FUNCTIONS = [
    """
CREATE OR REPLACE FUNCTION cipher_entity_evidence_mark(keys jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    INSERT INTO entity_evidence (dataset_id, entity_id, is_stale, date_mentions_changed)
    SELECT DISTINCT k->>0, k->>1, true, clock_timestamp() FROM jsonb_array_elements(keys) k
    WHERE EXISTS (SELECT 1 FROM dataset d WHERE d.id = k->>0)  -- a dataset or entity being deleted takes its rows
      AND EXISTS (SELECT 1 FROM entity e WHERE e.id = k->>1)
    ON CONFLICT (dataset_id, entity_id)
    DO UPDATE SET is_stale = true, date_mentions_changed = clock_timestamp();
END
$$
""",
    """
CREATE OR REPLACE FUNCTION cipher_entity_evidence_stale() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE keys jsonb;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT jsonb_agg(DISTINCT jsonb_build_array(d, entity_id)) INTO keys FROM cipher_new, unnest(dataset_ids) d
        WHERE entity_id IS NOT NULL;
    ELSIF TG_OP = 'DELETE' THEN
        SELECT jsonb_agg(DISTINCT jsonb_build_array(d, entity_id)) INTO keys FROM cipher_old, unnest(dataset_ids) d
        WHERE entity_id IS NOT NULL;
    ELSE
        SELECT jsonb_agg(DISTINCT k) INTO keys FROM (
            SELECT jsonb_build_array(d, x.entity_id) AS k
            FROM cipher_new n JOIN cipher_old o USING (id),
                LATERAL (VALUES (n.dataset_ids, n.entity_id), (o.dataset_ids, o.entity_id)) x(dataset_ids, entity_id),
                unnest(x.dataset_ids) d
            WHERE x.entity_id IS NOT NULL
              AND (n.entity_id IS DISTINCT FROM o.entity_id OR n.dataset_ids IS DISTINCT FROM o.dataset_ids
                   OR n.file_id IS DISTINCT FROM o.file_id OR n.field_path IS DISTINCT FROM o.field_path
                   OR n.extractor IS DISTINCT FROM o.extractor)
        ) changed;
    END IF;
    IF keys IS NOT NULL THEN
        PERFORM cipher_entity_evidence_mark(keys);
    END IF;
    RETURN NULL;
END
$$
""",
]

ENTITY_EVIDENCE_STALE_TRIGGERS = [
    "DROP TRIGGER IF EXISTS cipher_entity_evidence_insert ON mention",
    "DROP TRIGGER IF EXISTS cipher_entity_evidence_update ON mention",
    "DROP TRIGGER IF EXISTS cipher_entity_evidence_delete ON mention",
    "CREATE TRIGGER cipher_entity_evidence_insert AFTER INSERT ON mention REFERENCING NEW TABLE AS cipher_new "
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_entity_evidence_stale()",
    "CREATE TRIGGER cipher_entity_evidence_update AFTER UPDATE ON mention "
    "REFERENCING OLD TABLE AS cipher_old NEW TABLE AS cipher_new FOR EACH STATEMENT EXECUTE FUNCTION cipher_entity_evidence_stale()",
    "CREATE TRIGGER cipher_entity_evidence_delete AFTER DELETE ON mention REFERENCING OLD TABLE AS cipher_old "
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_entity_evidence_stale()",
]


ENRICHMENT_DATASET_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_enrichment_dataset() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.dataset_id IS NULL AND NEW.enrichable_type = 'FILE' THEN
        SELECT dataset_id INTO NEW.dataset_id FROM file WHERE id = NEW.enrichable_id;
    END IF;
    RETURN NEW;
END $$
"""
ENRICHMENT_DATASET_TRIGGER = (
    "CREATE TRIGGER cipher_enrichment_dataset BEFORE INSERT ON enrichment "
    "FOR EACH ROW EXECUTE FUNCTION cipher_enrichment_dataset()"
)


def install_touch_triggers(metadata: MetaData) -> None:
    """Create the trigger function and triggers whenever `metadata.create_all` builds the schema."""

    @event.listens_for(metadata, "after_create")
    def _create(target, connection, **kw) -> None:  # noqa: ANN001
        # `create_all` runs on every API start: only add missing triggers. Dropping and recreating
        # them takes an exclusive lock on each table and deadlocks against a running pipeline.
        connection.execute(DDL(TOUCH_FUNCTION))
        # DDL() formats its text with `%`: escape the format() placeholders (`%1$I`)
        connection.execute(DDL(TOUCH_PARENTS_FUNCTION.replace("%", "%%")))
        connection.execute(DDL(TOUCH_MOVED_PARENTS_FUNCTION.replace("%", "%%")))
        connection.execute(DDL(TOUCH_NAME_GROUP_FUNCTION))
        for table, column in CHANGE_COLUMNS.items():
            if table in target.tables and not _has_trigger(connection, table, "cipher_touch"):
                for statement in touch_trigger_sql(table, column):
                    connection.execute(DDL(statement))
        for touch in PARENT_TOUCHES:
            if touch.child in target.tables and not _has_trigger(connection, touch.child, touch.name):
                for statement in parent_touch_sql(touch):
                    connection.execute(DDL(statement))
        if "enrichment" in target.tables and not _has_trigger(connection, "enrichment", "cipher_enrichment_dataset"):
            connection.execute(DDL(ENRICHMENT_DATASET_FUNCTION))
            connection.execute(DDL(ENRICHMENT_DATASET_TRIGGER))
        if "mention" in target.tables and not _has_trigger(connection, "mention", "cipher_touch_name_group"):
            for statement in NAME_GROUP_TOUCH_SQL:
                connection.execute(DDL(statement))
        if "name_group" in target.tables and not _has_trigger(connection, "mention", "cipher_name_group_insert"):
            for statement in [*NAME_GROUP_STALE_FUNCTIONS, *NAME_GROUP_STALE_TRIGGERS]:
                connection.execute(DDL(statement))
        if "entity_evidence" in target.tables and not _has_trigger(
            connection, "mention", "cipher_entity_evidence_insert"
        ):
            for statement in [*ENTITY_EVIDENCE_STALE_FUNCTIONS, *ENTITY_EVIDENCE_STALE_TRIGGERS]:
                connection.execute(DDL(statement))


def _has_trigger(connection, table: str, name: str) -> bool:  # noqa: ANN001
    return (
        connection.execute(
            text("SELECT 1 FROM pg_trigger WHERE tgname = :name AND tgrelid = to_regclass(:table)"),
            {"table": f'"{table}"', "name": name},
        ).first()
        is not None
    )
