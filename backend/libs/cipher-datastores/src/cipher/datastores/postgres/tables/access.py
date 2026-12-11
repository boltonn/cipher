"""Row-level security for knowledge that belongs to datasets. See docs/access-control.md §2.

Entities, relationships and events carry `dataset_ids`: a user who is a member of any one of
them (or any one is open) can see the row, and members can change it. The API enforces it per
transaction: a non-admin request runs as `cipher_member` with `cipher.dataset_ids` (readable)
and `cipher.member_dataset_ids` (writable) set (`postgres/scope.py`).
Admins and pipelines run as the owning role, which row-level security doesn't apply to.

Detail tables (person, organization, selector, group, vehicle, name keys, event participants and places)
follow their entity or event; per-dataset tables (mentions, matches, mention relationships,
relationship candidates, identity documents) follow their `dataset_id`. Files, text, chunks and images stay
route-guarded: row-level security would stop text search from using its indexes.
"""

from sqlalchemy import DDL, MetaData, event, text

MEMBER_ROLE = "cipher_member"
SCOPE_SETTING = "cipher.dataset_ids"
MEMBER_SCOPE_SETTING = "cipher.member_dataset_ids"

SCOPE_FUNCTIONS = [
    # Readable: the user's datasets plus open ones.
    """
CREATE OR REPLACE FUNCTION cipher_scope() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('cipher.dataset_ids', true), ''), '{}')::text[]
$$
""",
    # Writable: only the datasets the user is a member of.
    """
CREATE OR REPLACE FUNCTION cipher_member_scope() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('cipher.member_dataset_ids', true), ''), '{}')::text[]
$$
""",
]

ROLE_SQL = [
    f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{MEMBER_ROLE}') "
    f"THEN CREATE ROLE {MEMBER_ROLE} NOLOGIN; END IF; END $$",
    f"GRANT {MEMBER_ROLE} TO CURRENT_USER",
    f"GRANT USAGE ON SCHEMA public TO {MEMBER_ROLE}",
    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {MEMBER_ROLE}",
    f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {MEMBER_ROLE}",
    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {MEMBER_ROLE}",
    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {MEMBER_ROLE}",
]

_IN_DATASETS = "dataset_ids && cipher_scope()"
_IN_DATASET = "dataset_id = ANY (cipher_scope())"


def _of_entity(table: str, column: str = "entity_id") -> str:
    return f"EXISTS (SELECT 1 FROM entity e WHERE e.id = {table}.{column})"


def _of_event(table: str) -> str:
    return f"EXISTS (SELECT 1 FROM event v WHERE v.id = {table}.event_id)"


VISIBILITY: dict[str, tuple[str, bool]] = {
    "entity": (_IN_DATASETS, True),
    "entity_relationship": (_IN_DATASETS, True),
    "event": (_IN_DATASETS, True),
    "person": ("EXISTS (SELECT 1 FROM entity e WHERE e.person_id = person.id)", False),
    "organization": (_of_entity("organization"), False),
    "vehicle": (_of_entity("vehicle"), False),
    "selector": (_of_entity("selector"), False),
    "entity_group": (_of_entity("entity_group"), False),
    "entity_name_key": (_of_entity("entity_name_key"), False),
    "event_participant": (_of_event("event_participant"), False),
    "event_place": (_of_event("event_place"), False),
    "location": (f"{_IN_DATASET} OR EXISTS (SELECT 1 FROM entity e WHERE e.location_id = location.id)", False),
    "mention": (_IN_DATASET, True),
    "identity_document": (_IN_DATASET, True),
    "entity_match": (_IN_DATASET, True),
    "mention_relationship": (_IN_DATASET, True),
    "entity_relationship_candidate": (_IN_DATASET, True),
}
"""Table -> (who can see a row, whether a new row must already be visible).

Detail rows are written before or alongside their entity, so inserting them isn't checked;
updates aren't either (detaching a dataset can leave a row you no longer see).
"""


def policy_sql(table: str, visible: str, *, check_insert: bool) -> list[str]:
    """Statements (re)creating the row-level security policies on `table`: read open + member datasets, write member ones."""
    writable = visible.replace("cipher_scope()", "cipher_member_scope()")
    statements = [f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY']
    for name in ("cipher_read", "cipher_insert", "cipher_update", "cipher_delete"):
        statements.append(f'DROP POLICY IF EXISTS {name} ON "{table}"')
    return [
        *statements,
        f'CREATE POLICY cipher_read ON "{table}" FOR SELECT TO {MEMBER_ROLE} USING ({visible})',
        f'CREATE POLICY cipher_insert ON "{table}" FOR INSERT TO {MEMBER_ROLE} '
        f"WITH CHECK ({writable if check_insert else 'true'})",
        f'CREATE POLICY cipher_update ON "{table}" FOR UPDATE TO {MEMBER_ROLE} USING ({writable}) WITH CHECK (true)',
        f'CREATE POLICY cipher_delete ON "{table}" FOR DELETE TO {MEMBER_ROLE} USING ({writable})',
    ]


TRIGGER_FUNCTIONS = [
    # A new row starts in the dataset it was found in.
    """
CREATE OR REPLACE FUNCTION cipher_seed_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF cardinality(NEW.dataset_ids) = 0 AND NEW.dataset_id IS NOT NULL THEN
        NEW.dataset_ids := ARRAY[NEW.dataset_id::text];
    END IF;
    RETURN NEW;
END
$$
""",
    # A relationship found in no one dataset (a face co-occurrence) belongs where both ends do.
    """
CREATE OR REPLACE FUNCTION cipher_seed_relationship_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF cardinality(NEW.dataset_ids) = 0 THEN
        IF NEW.dataset_id IS NOT NULL THEN
            NEW.dataset_ids := ARRAY[NEW.dataset_id::text];
        ELSE
            NEW.dataset_ids := coalesce((
                SELECT array(SELECT unnest(s.dataset_ids) INTERSECT SELECT unnest(t.dataset_ids))
                FROM entity s, entity t WHERE s.id = NEW.src_entity_id AND t.id = NEW.dst_entity_id
            ), '{}');
        END IF;
    END IF;
    RETURN NEW;
END
$$
""",
    # Resolving a mention to an entity puts the entity in the mention's dataset.
    """
CREATE OR REPLACE FUNCTION cipher_mention_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    UPDATE entity e SET dataset_ids = ARRAY(SELECT DISTINCT unnest(e.dataset_ids || n.ids))
    FROM (
        SELECT entity_id, array_agg(DISTINCT dataset_id::text) AS ids
        FROM cipher_new WHERE entity_id IS NOT NULL GROUP BY entity_id
    ) n
    WHERE e.id = n.entity_id AND NOT e.dataset_ids @> n.ids;
    RETURN NULL;
END
$$
""",
    # Deleting a dataset takes it out of everything it was attached to; what still belongs to
    # another dataset survives (its found-in dataset is cleared), provisional leftovers go.
    """
CREATE OR REPLACE FUNCTION cipher_dataset_detach() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE gone text := OLD.id::text;
BEGIN
    UPDATE entity SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE entity_relationship SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE event SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE selector s SET dataset_id = NULL
    FROM entity e
    WHERE s.dataset_id = OLD.id AND e.id = s.entity_id AND cardinality(e.dataset_ids) > 0
      AND NOT EXISTS (
          SELECT 1 FROM selector x WHERE x.dataset_id IS NULL
          AND x.selector_type = s.selector_type AND x.normalized_value = s.normalized_value
      );
    UPDATE entity_group g SET dataset_id = NULL
    FROM entity e WHERE g.dataset_id = OLD.id AND e.id = g.entity_id AND cardinality(e.dataset_ids) > 0;
    UPDATE entity SET dataset_id = NULL WHERE dataset_id = OLD.id AND cardinality(dataset_ids) > 0;
    UPDATE entity_relationship SET dataset_id = NULL WHERE dataset_id = OLD.id AND cardinality(dataset_ids) > 0;
    UPDATE event SET dataset_id = NULL WHERE dataset_id = OLD.id AND cardinality(dataset_ids) > 0;
    DELETE FROM entity
    WHERE cardinality(dataset_ids) = 0 AND dataset_id IS NULL AND NOT is_verified AND is_provisional;
    RETURN OLD;
END
$$
""",
]

TRIGGER_SQL: dict[tuple[str, str], list[str]] = (
    {
        (table, "cipher_seed_dataset_ids"): [
            f'DROP TRIGGER IF EXISTS cipher_seed_dataset_ids ON "{table}"',
            f'CREATE TRIGGER cipher_seed_dataset_ids BEFORE INSERT ON "{table}" '
            f"FOR EACH ROW EXECUTE FUNCTION {function}()",
        ]
        for table, function in (
            ("entity", "cipher_seed_dataset_ids"),
            ("event", "cipher_seed_dataset_ids"),
            ("entity_relationship", "cipher_seed_relationship_dataset_ids"),
        )
    }
    | {
        ("mention", f"cipher_mention_dataset_ids_{op.lower()}"): [
            f'DROP TRIGGER IF EXISTS cipher_mention_dataset_ids_{op.lower()} ON "mention"',
            f'CREATE TRIGGER cipher_mention_dataset_ids_{op.lower()} AFTER {op} ON "mention" '
            "REFERENCING NEW TABLE AS cipher_new FOR EACH STATEMENT EXECUTE FUNCTION cipher_mention_dataset_ids()",
        ]
        for op in ("INSERT", "UPDATE")
    }
    | {
        ("dataset", "cipher_dataset_detach"): [
            'DROP TRIGGER IF EXISTS cipher_dataset_detach ON "dataset"',
            'CREATE TRIGGER cipher_dataset_detach BEFORE DELETE ON "dataset" '
            "FOR EACH ROW EXECUTE FUNCTION cipher_dataset_detach()",
        ],
    }
)


def access_sql() -> list[str]:
    """Every statement setting up dataset access, in order (idempotent)."""
    statements = [*SCOPE_FUNCTIONS, *ROLE_SQL, *TRIGGER_FUNCTIONS]
    for table, (visible, check_insert) in VISIBILITY.items():
        statements += policy_sql(table, visible, check_insert=check_insert)
    for trigger_statements in TRIGGER_SQL.values():
        statements += trigger_statements
    return statements


def install_access(metadata: MetaData) -> None:
    """Set up dataset access whenever `metadata.create_all` builds the schema.

    `create_all` runs on every API start, so only what's missing is added: recreating triggers
    or policies takes an exclusive lock on each table and deadlocks against a running pipeline.
    """

    @event.listens_for(metadata, "after_create")
    def _create(target, connection, **kw) -> None:  # noqa: ANN001
        if connection.execute(text("SELECT to_regprocedure('cipher_scope()')")).scalar() is not None:
            return
        for statement in access_sql():
            connection.execute(DDL(statement.replace("%", "%%")))
