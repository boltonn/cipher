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
    "entity_group": "date_updated",
    "entity_match": "date_updated",
    "entity_relationship": "date_updated",
    "entity_relationship_candidate": "date_updated",
    "event": "date_updated",
    "event_participant": "date_updated",
    "event_place": "date_updated",
    "extracted_text": "date_last_updated",
    "face": "date_updated",
    "face_match": "date_updated",
    "file": "date_updated",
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
    ParentTouch("chunk", "file_id", "file"),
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
    ParentTouch("mention_relationship", "file_id", "extracted_text", key="file_id"),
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

TOUCH_NAME_GROUP_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_touch_name_group() RETURNS trigger AS $$
DECLARE
    gone record;
BEGIN
    -- A name group has no row of its own: mark one remaining unresolved mention of each group changed.
    FOR gone IN
        SELECT DISTINCT dataset_id, normalized_value FROM cipher_old
        WHERE entity_id IS NULL AND normalized_value IS NOT NULL
    LOOP
        UPDATE mention SET date_updated = clock_timestamp() WHERE ctid = (
            SELECT ctid FROM mention
            WHERE dataset_id = gone.dataset_id AND normalized_value = gone.normalized_value AND entity_id IS NULL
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
            f'CREATE TRIGGER {touch.name}_moved AFTER UPDATE ON "{touch.child}" REFERENCING OLD TABLE AS cipher_old '
            f"FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_parents({arguments})",
        ]
    return statements


NAME_GROUP_TOUCH_SQL = [
    'DROP TRIGGER IF EXISTS cipher_touch_name_group ON "mention"',
    'CREATE TRIGGER cipher_touch_name_group AFTER DELETE ON "mention" REFERENCING OLD TABLE AS cipher_old '
    "FOR EACH STATEMENT EXECUTE FUNCTION cipher_touch_name_group()",
]


def install_touch_triggers(metadata: MetaData) -> None:
    """Create the trigger function and triggers whenever `metadata.create_all` builds the schema."""

    @event.listens_for(metadata, "after_create")
    def _create(target, connection, **kw) -> None:  # noqa: ANN001
        # `create_all` runs on every API start: only add missing triggers. Dropping and recreating
        # them takes an exclusive lock on each table and deadlocks against a running pipeline.
        connection.execute(DDL(TOUCH_FUNCTION))
        # DDL() formats its text with `%`: escape the format() placeholders (`%1$I`)
        connection.execute(DDL(TOUCH_PARENTS_FUNCTION.replace("%", "%%")))
        connection.execute(DDL(TOUCH_NAME_GROUP_FUNCTION))
        for table, column in CHANGE_COLUMNS.items():
            if table in target.tables and not _has_trigger(connection, table, "cipher_touch"):
                for statement in touch_trigger_sql(table, column):
                    connection.execute(DDL(statement))
        for touch in PARENT_TOUCHES:
            if touch.child in target.tables and not _has_trigger(connection, touch.child, touch.name):
                for statement in parent_touch_sql(touch):
                    connection.execute(DDL(statement))
        if "mention" in target.tables and not _has_trigger(connection, "mention", "cipher_touch_name_group"):
            for statement in NAME_GROUP_TOUCH_SQL:
                connection.execute(DDL(statement))


def _has_trigger(connection, table: str, name: str) -> bool:  # noqa: ANN001
    return (
        connection.execute(
            text("SELECT 1 FROM pg_trigger WHERE tgname = :name AND tgrelid = to_regclass(:table)"),
            {"table": f'"{table}"', "name": name},
        ).first()
        is not None
    )
