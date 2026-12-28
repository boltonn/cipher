"""Row-level security for knowledge that belongs to datasets. See docs/access-control.md §2.

Entities, relationships and events carry `dataset_ids` (never a single dataset): a user who is a member of any one of
them (or any one is open) can see the row, and members can change it. The API enforces it per
transaction: a non-admin request runs as `cipher_member` with `cipher.dataset_ids` (readable)
and `cipher.member_dataset_ids` (writable) set (`postgres/scope.py`).
Admins and pipelines run as the owning role, which row-level security doesn't apply to.

Detail tables (person, organization, selector, group, vehicle, name keys, event participants and places)
follow their entity or event; per-dataset tables (matches, relationship candidates) follow their
`dataset_id`. Shared content (texts, chunks, images, faces, identity documents) and the evidence found in it
(mentions, mention relationships) carry `dataset_ids`, derived from the `file` rows holding the content
(`cipher_content_datasets`); a file follows its `dataset_id`. See docs/proposals/shared-content.md.

Every table holding content from the data (text, names, contacts, samples, notes about it) is
listed in `VISIBILITY`, so no query can return it to someone outside its datasets.
`tests/test_content_tables_secured.py` fails when a table is neither listed nor in `NOT_CONTENT` (with why).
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

# Under row-level security Postgres checks the policy before any condition whose function isn't marked LEAKPROOF,
# so such a condition can't be looked up in an index: a non-admin's email or name lookup read whole tables.
# A function belongs here only if neither its result nor an error it raises can tell a reader about a hidden row.
# Never list casts from text (`::timestamptz`, `::int`): their errors quote the value ("invalid input syntax ...").
# LIKE / ILIKE raise only on a pattern ending in a backslash: build patterns with `contains_pattern`.
LEAKPROOF_FUNCTIONS = (
    "jsonb_exists(jsonb, text)",  # metadata ? 'message_id'
    "jsonb_object_field_text(jsonb, text)",  # metadata ->> 'message_id'
    "lower(text)",
    "textlike(text, text)",  # LIKE
    "texticlike(text, text)",  # ILIKE
    "similarity_op(text, text)",  # % (pg_trgm)
)

# Marks what isn't yet. A dump doesn't carry the marks, so every API start checks them. Only a superuser may set
# them: without one (managed Postgres) everything still works, slower for non-admins.
LEAKPROOF_SQL = f"""
DO $$
DECLARE signature text;
BEGIN
    FOREACH signature IN ARRAY ARRAY[{", ".join(f"'{function}'" for function in LEAKPROOF_FUNCTIONS)}] LOOP
        IF EXISTS (SELECT FROM pg_proc WHERE oid = to_regprocedure(signature) AND NOT proleakproof) THEN
            EXECUTE format('ALTER FUNCTION %s LEAKPROOF', to_regprocedure(signature));
        END IF;
    END LOOP;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE WARNING 'Searches by non-admins will be slow: marking functions LEAKPROOF needs a Postgres superuser (%)', SQLERRM;
END $$
"""

# The lookups a non-admin's everyday pages need, fast without the marks above (RDS has no superuser). Each runs as the
# tables' owner, past the policies, so it must limit itself to `cipher_scope()` and return ids only: the caller reads
# the rows under the policies again. Outside a restricted request the scope is empty and so is the answer.
LOOKUP_FUNCTIONS = [
    """
CREATE OR REPLACE FUNCTION cipher_find_files(lookup text, wanted text) RETURNS SETOF varchar
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public SET plan_cache_mode = force_custom_plan ROWS 100 AS $$
BEGIN
    CASE lookup
    WHEN 'meaningful_hash' THEN RETURN QUERY SELECT f.id FROM file f WHERE f.dataset_id = ANY (cipher_scope())
        AND f.metadata ? 'meaningful_hash' AND f.metadata->>'meaningful_hash' = wanted;
    WHEN 'conversation_id' THEN RETURN QUERY SELECT f.id FROM file f WHERE f.dataset_id = ANY (cipher_scope())
        AND f.metadata ? 'conversation_id' AND f.metadata->>'conversation_id' = wanted;
    WHEN 'subject_like' THEN RETURN QUERY SELECT f.id FROM file f WHERE f.dataset_id = ANY (cipher_scope())
        AND f.filetype_group = 'email' AND lower(f.metadata->>'title') LIKE wanted;
    WHEN 'filename_like' THEN RETURN QUERY SELECT f.id FROM file f WHERE f.dataset_id = ANY (cipher_scope())
        AND f.filename ILIKE wanted;
    END CASE;
END
$$
""",
    """
CREATE OR REPLACE FUNCTION cipher_find_entities(name text, name_like text, min_similarity double precision) RETURNS SETOF varchar
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public SET plan_cache_mode = force_custom_plan ROWS 1000 AS $$
BEGIN
    RETURN QUERY SELECT e.id FROM entity e WHERE e.dataset_ids && cipher_scope()
        AND (e.display_name_normalized ILIKE name_like
             OR (e.display_name_normalized % name AND similarity(e.display_name_normalized, name) >= min_similarity));
END
$$
""",
    # Counts, not ids: the policy on `selector` looks up each one's entity in turn, this joins them once.
    """
CREATE OR REPLACE FUNCTION cipher_selector_counts(wanted text[])
RETURNS TABLE (selector_type varchar, selector_subtype varchar, selector_count bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public SET plan_cache_mode = force_custom_plan ROWS 50 AS $$
BEGIN
    RETURN QUERY SELECT s.selector_type, s.selector_subtype, count(*) FROM selector s JOIN entity e ON e.id = s.entity_id
        WHERE e.dataset_ids && cipher_scope() AND (wanted IS NULL OR s.dataset_ids && wanted) GROUP BY 1, 2;
END
$$
""",
]

_IN_DATASETS = "dataset_ids && cipher_scope()"
_IN_DATASET = "dataset_id = ANY (cipher_scope())"


def _of_entity(table: str, column: str = "entity_id") -> str:
    return f"EXISTS (SELECT 1 FROM entity e WHERE e.id = {table}.{column})"


def _of_event(table: str) -> str:
    return f"EXISTS (SELECT 1 FROM event v WHERE v.id = {table}.event_id)"


def _of_file(table: str) -> str:
    return f"EXISTS (SELECT 1 FROM file f WHERE f.id = {table}.file_id)"


# Enum columns store member names (DATASET, FILE, IMAGE, ENTITY); an image is keyed by its sha256.
_COMMENT_TARGET = (
    "(commentable_type = 'DATASET' AND commentable_id = ANY (cipher_scope())) "
    "OR (commentable_type = 'FILE' AND EXISTS (SELECT 1 FROM file f WHERE f.id = comment.commentable_id)) "
    "OR (commentable_type = 'IMAGE' AND EXISTS (SELECT 1 FROM image i WHERE i.id = comment.commentable_id)) "
    "OR (commentable_type = 'ENTITY' AND EXISTS (SELECT 1 FROM entity e WHERE e.id = comment.commentable_id))"
)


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
    "location": (f"{_IN_DATASETS} OR EXISTS (SELECT 1 FROM entity e WHERE e.location_id = location.id)", False),
    "file": (_IN_DATASET, False),
    "extracted_text": (_IN_DATASETS, False),
    "chunk": (_IN_DATASETS, False),
    "image": (_IN_DATASETS, False),
    "face": (_IN_DATASETS, False),
    "emblem": (_IN_DATASETS, False),
    "identity_document": (_IN_DATASETS, False),
    "mention": (_IN_DATASETS, True),
    "mention_relationship": (_IN_DATASETS, True),
    "entity_match": (_IN_DATASET, True),
    "entity_relationship_candidate": (_IN_DATASET, True),
    "entity_graph_metric": (_IN_DATASET, True),
    "name_group": (_IN_DATASET, False),
    "entity_evidence": (_IN_DATASET, False),
    "dataset_profile": (_IN_DATASET, False),
    "table_mapping": (_IN_DATASET, True),
    "contact": (_of_file("contact"), False),
    "comment": (_COMMENT_TARGET, True),
}
"""Table -> (who can see a row, whether a new row must already be visible).

Precounts (`name_group`, `entity_evidence`, `dataset_profile`) are per dataset; contacts follow their
file; a comment follows what it's on.

Detail rows are written before or alongside their entity, so inserting them isn't checked;
updates aren't either (detaching a dataset can leave a row you no longer see).
"""


NOT_CONTENT: dict[str, str] = {
    "alembic_version": "migration bookkeeping",
    "spatial_ref_sys": "PostGIS reference data",
    "user": "accounts; routes return only the caller (admins: everyone)",
    "user_dataset_access": "memberships",
    "dataset": "names and settings; discoverable ones are listed to everyone by design",
    "search": "a user's own search history, filtered by user_id in its repository",
    "translation": "a cache keyed by the hash of the source text: a row is found only from text the reader "
    "already holds, and is shared across datasets so a member's lookup must hit rows translated for others",
    "tag": "labels (a tag name, a score) on rows the reader reaches through their own secured tables",
    "tag_definition": "the tag vocabulary",
    "face_match": "face-to-person scores, ids only; faces and persons are secured",
    "emblem_match": "emblem-to-owner scores, ids only; emblems and entities are secured",
    "enrichment": "pipeline step status per item, ids only",
    "enrichment_run": "pipeline run timings and counts",
}
"""Tables deliberately left without row-level security, and why. Anything else must be in `VISIBILITY`."""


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
    # A relationship created without datasets (a face co-occurrence) belongs where both ends do.
    """
CREATE OR REPLACE FUNCTION cipher_seed_relationship_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF cardinality(NEW.dataset_ids) = 0 THEN
        NEW.dataset_ids := coalesce((
            SELECT array(SELECT unnest(s.dataset_ids) INTERSECT SELECT unnest(t.dataset_ids))
            FROM entity s, entity t WHERE s.id = NEW.src_entity_id AND t.id = NEW.dst_entity_id
        ), '{}');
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
        SELECT entity_id, array_agg(DISTINCT d) AS ids
        FROM cipher_new, unnest(dataset_ids) d WHERE entity_id IS NOT NULL GROUP BY entity_id
    ) n
    WHERE e.id = n.entity_id AND NOT e.dataset_ids @> n.ids;
    RETURN NULL;
END
$$
""",
    # A place, selector or group is in exactly the datasets its entity is in (an entity in none yet --
    # a place being created -- leaves its detail's own).
    """
CREATE OR REPLACE FUNCTION cipher_detail_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF cardinality(NEW.dataset_ids) = 0 THEN
        RETURN NULL;
    END IF;
    UPDATE location l SET dataset_ids = NEW.dataset_ids
    WHERE l.id = NEW.location_id AND l.dataset_ids IS DISTINCT FROM NEW.dataset_ids;
    UPDATE selector s SET dataset_ids = NEW.dataset_ids
    WHERE s.entity_id = NEW.id AND s.dataset_ids IS DISTINCT FROM NEW.dataset_ids;
    UPDATE entity_group g SET dataset_ids = NEW.dataset_ids
    WHERE g.entity_id = NEW.id AND g.dataset_ids IS DISTINCT FROM NEW.dataset_ids;
    RETURN NULL;
END
$$
""",
    # A selector or group written for an entity starts in its entity's datasets too.
    """
CREATE OR REPLACE FUNCTION cipher_seed_detail_dataset_ids() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    NEW.dataset_ids := ARRAY(
        SELECT DISTINCT d FROM unnest(NEW.dataset_ids || coalesce(
            (SELECT e.dataset_ids FROM entity e WHERE e.id = NEW.entity_id), '{}'
        )) d
    );
    RETURN NEW;
END
$$
""",
    # Shared content's datasets are those of the files holding it: recompute them for these texts and
    # bytes (call once per batch after writing files or content). Rows already right aren't rewritten,
    # since rewriting a row re-inserts it into every index. Generic plans: plans made for each call's
    # arrays took 1.5 s a batch of 200 texts on Enron, the generic ones 30-70 ms.
    """
CREATE OR REPLACE FUNCTION cipher_content_datasets(text_ids text[], sha256s text[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public SET plan_cache_mode = force_generic_plan AS $$
BEGIN
    UPDATE extracted_text t SET dataset_ids = d.ids
    FROM (
        SELECT t2.id, coalesce(array(
            SELECT DISTINCT f.dataset_id::text FROM file f WHERE f.text_id = t2.id ORDER BY 1
        ), '{}') AS ids
        FROM extracted_text t2 WHERE t2.id = ANY (text_ids)
    ) d
    WHERE t.id = d.id AND t.dataset_ids IS DISTINCT FROM d.ids;
    UPDATE chunk c SET dataset_ids = t.dataset_ids
    FROM extracted_text t
    WHERE t.id = ANY (text_ids) AND c.text_id = t.id AND c.dataset_ids IS DISTINCT FROM t.dataset_ids;
    -- The copy-level filter fields on chunks: the union over the text's copies (`*_all`: on every copy).
    WITH copies AS (
        SELECT f.id, f.text_id, f.metadata, f.source_tags, f.message_states,
               cast(coalesce(f.metadata->>'date_sent', f.metadata->>'date_content_created') AS timestamptz) AS dt
        FROM file f WHERE f.text_id = ANY (text_ids)
    ), per_text AS (
        SELECT text_id, count(*) AS n, min(dt) AS lo, max(dt) AS hi FROM copies GROUP BY text_id
    ), addresses AS (
        SELECT c.text_id, x.role, lower(btrim(x.value, ' <>')) AS address
        FROM copies c, LATERAL (
            SELECT 'sender', c.metadata->'sent_from'->>'value'
            UNION ALL SELECT 'sender', c.metadata->'sender'->>'value'
            UNION ALL SELECT 'recipient', p->>'value' FROM jsonb_array_elements(
                coalesce(c.metadata->'sent_to', '[]') || coalesce(c.metadata->'cc', '[]')
                || coalesce(c.metadata->'bcc', '[]')
            ) p WHERE jsonb_typeof(p) = 'object'
        ) x(role, value)
        WHERE x.value IS NOT NULL AND btrim(x.value, ' <>') <> ''
    ), labels AS (
        SELECT c.text_id, 'source_tags' AS kind, v, count(DISTINCT c.id) AS k
        FROM copies c, jsonb_array_elements_text(coalesce(c.source_tags, '[]')) v GROUP BY 1, 2, 3
        UNION ALL
        SELECT c.text_id, 'message_states', v, count(DISTINCT c.id)
        FROM copies c, jsonb_array_elements_text(coalesce(c.message_states, '[]')) v GROUP BY 1, 2, 3
    ), fields AS (
        SELECT t.text_id, t.lo, t.hi,
            array(SELECT DISTINCT a.address FROM addresses a WHERE a.text_id = t.text_id AND a.role = 'sender' ORDER BY 1) AS senders,
            array(SELECT DISTINCT a.address FROM addresses a WHERE a.text_id = t.text_id AND a.role = 'recipient' ORDER BY 1) AS recipients,
            array(SELECT l.v FROM labels l WHERE l.text_id = t.text_id AND l.kind = 'source_tags' ORDER BY 1) AS source_tags,
            array(SELECT l.v FROM labels l WHERE l.text_id = t.text_id AND l.kind = 'message_states' ORDER BY 1) AS message_states,
            array(SELECT l.v FROM labels l WHERE l.text_id = t.text_id AND l.kind = 'source_tags' AND l.k = t.n ORDER BY 1) AS source_tags_all,
            array(SELECT l.v FROM labels l WHERE l.text_id = t.text_id AND l.kind = 'message_states' AND l.k = t.n ORDER BY 1) AS message_states_all
        FROM per_text t
    )
    UPDATE chunk c SET date_content = coalesce(d.lo, c.date_content), date_content_min = d.lo, date_content_max = d.hi,
        sender_addresses = d.senders, recipient_addresses = d.recipients,
        source_tags = d.source_tags, message_states = d.message_states,
        source_tags_all = d.source_tags_all, message_states_all = d.message_states_all
    FROM fields d
    WHERE c.text_id = d.text_id AND (
        c.date_content_min, c.date_content_max, c.sender_addresses, c.recipient_addresses, c.source_tags,
        c.message_states, c.source_tags_all, c.message_states_all
    ) IS DISTINCT FROM (
        d.lo, d.hi, d.senders, d.recipients, d.source_tags, d.message_states, d.source_tags_all, d.message_states_all
    );
    -- A summary of a file without text hangs on its bytes: the datasets and copy fields of those copies.
    UPDATE chunk c SET dataset_ids = d.ids
    FROM (
        SELECT c2.id, coalesce(array(
            SELECT DISTINCT f.dataset_id::text FROM file f WHERE f.sha256 = c2.sha256 AND f.text_id IS NULL ORDER BY 1
        ), '{}') AS ids
        FROM chunk c2 WHERE c2.sha256 = ANY (sha256s)
    ) d
    WHERE c.id = d.id AND c.dataset_ids IS DISTINCT FROM d.ids;
    WITH copies AS (
        SELECT f.id, f.sha256, f.source_tags, f.message_states,
               cast(coalesce(f.metadata->>'date_sent', f.metadata->>'date_content_created') AS timestamptz) AS dt
        FROM file f WHERE f.sha256 = ANY (sha256s) AND f.text_id IS NULL
          AND EXISTS (SELECT 1 FROM chunk s WHERE s.sha256 = f.sha256)
    ), per_bytes AS (
        SELECT sha256, count(*) AS n, min(dt) AS lo, max(dt) AS hi FROM copies GROUP BY sha256
    ), labels AS (
        SELECT c.sha256, 'source_tags' AS kind, v, count(DISTINCT c.id) AS k
        FROM copies c, jsonb_array_elements_text(coalesce(c.source_tags, '[]')) v GROUP BY 1, 2, 3
        UNION ALL
        SELECT c.sha256, 'message_states', v, count(DISTINCT c.id)
        FROM copies c, jsonb_array_elements_text(coalesce(c.message_states, '[]')) v GROUP BY 1, 2, 3
    ), fields AS (
        SELECT b.sha256, b.lo, b.hi,
            array(SELECT l.v FROM labels l WHERE l.sha256 = b.sha256 AND l.kind = 'source_tags' ORDER BY 1) AS source_tags,
            array(SELECT l.v FROM labels l WHERE l.sha256 = b.sha256 AND l.kind = 'message_states' ORDER BY 1) AS message_states,
            array(SELECT l.v FROM labels l WHERE l.sha256 = b.sha256 AND l.kind = 'source_tags' AND l.k = b.n ORDER BY 1) AS source_tags_all,
            array(SELECT l.v FROM labels l WHERE l.sha256 = b.sha256 AND l.kind = 'message_states' AND l.k = b.n ORDER BY 1) AS message_states_all
        FROM per_bytes b
    )
    UPDATE chunk c SET date_content = coalesce(d.lo, c.date_content), date_content_min = d.lo, date_content_max = d.hi,
        source_tags = d.source_tags, message_states = d.message_states,
        source_tags_all = d.source_tags_all, message_states_all = d.message_states_all
    FROM fields d
    WHERE c.sha256 = d.sha256 AND (
        c.date_content_min, c.date_content_max, c.source_tags, c.message_states, c.source_tags_all, c.message_states_all
    ) IS DISTINCT FROM (d.lo, d.hi, d.source_tags, d.message_states, d.source_tags_all, d.message_states_all);
    UPDATE mention m SET dataset_ids = t.dataset_ids
    FROM extracted_text t
    WHERE t.id = ANY (text_ids) AND m.mentioned_type = 'EXTRACTED_TEXT' AND m.mentioned_id = t.id
      AND m.file_id IS NULL AND m.dataset_ids IS DISTINCT FROM t.dataset_ids;
    UPDATE mention_relationship r SET dataset_ids = t.dataset_ids
    FROM extracted_text t
    WHERE t.id = ANY (text_ids) AND r.text_id = t.id AND r.dataset_ids IS DISTINCT FROM t.dataset_ids;
    UPDATE image i SET dataset_ids = d.ids
    FROM (
        SELECT i2.id, coalesce(array(
            SELECT DISTINCT f.dataset_id::text FROM file f WHERE f.sha256 = i2.id ORDER BY 1
        ), '{}') AS ids
        FROM image i2 WHERE i2.id = ANY (sha256s)
    ) d
    WHERE i.id = d.id AND i.dataset_ids IS DISTINCT FROM d.ids;
    UPDATE face x SET dataset_ids = i.dataset_ids
    FROM image i
    WHERE i.id = ANY (sha256s) AND x.image_id = i.id AND x.dataset_ids IS DISTINCT FROM i.dataset_ids;
    UPDATE identity_document x SET dataset_ids = d.ids
    FROM (
        SELECT DISTINCT x2.sha256, coalesce(array(
            SELECT DISTINCT f.dataset_id::text FROM file f WHERE f.sha256 = x2.sha256 ORDER BY 1
        ), '{}') AS ids
        FROM identity_document x2 WHERE x2.sha256 = ANY (sha256s)
    ) d
    WHERE x.sha256 = d.sha256 AND x.dataset_ids IS DISTINCT FROM d.ids;
END
$$
""",
    # A face or emblem that loses its owner is unassigned altogether, however it lost it. Deleting a person or
    # organization clears only the owner (`ON DELETE SET NULL`), and a representative must have one, so without
    # this the delete fails.
    """
CREATE OR REPLACE FUNCTION cipher_unassign() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.assignment_method := NULL;
    NEW.assignment_confidence := NULL;
    NEW.is_representative := false;
    NEW.is_primary := false;
    RETURN NEW;
END
$$
""",
    # Deleting a dataset takes it out of everything it was attached to; what still belongs to
    # another dataset survives; anything left in none goes.
    # Shared content and its evidence left in no dataset go too (texts take their chunks, images their faces).
    """
CREATE OR REPLACE FUNCTION cipher_dataset_detach() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE gone text := OLD.id::text;
BEGIN
    DELETE FROM mention_relationship WHERE dataset_ids = ARRAY[gone];
    DELETE FROM mention WHERE dataset_ids = ARRAY[gone];
    DELETE FROM identity_document WHERE dataset_ids = ARRAY[gone];
    DELETE FROM extracted_text WHERE dataset_ids = ARRAY[gone];
    DELETE FROM chunk WHERE dataset_ids = ARRAY[gone];
    DELETE FROM image WHERE dataset_ids = ARRAY[gone];
    DELETE FROM face WHERE dataset_ids = ARRAY[gone];
    UPDATE mention_relationship SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE mention SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE identity_document SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE extracted_text SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE chunk SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE image SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE face SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE entity SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE entity_relationship SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE event SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE selector SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    UPDATE entity_group SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    -- an entity still named by another dataset's mentions or links stays, in those datasets
    UPDATE entity e SET dataset_ids = ARRAY(
        SELECT DISTINCT d FROM (
            SELECT m.dataset_ids FROM mention m WHERE m.entity_id = e.id
            UNION ALL SELECT r.dataset_ids FROM entity_relationship r WHERE r.src_entity_id = e.id
            UNION ALL SELECT r.dataset_ids FROM entity_relationship r WHERE r.dst_entity_id = e.id
        ) held CROSS JOIN unnest(held.dataset_ids) AS d
    )
    WHERE e.dataset_ids = '{}';
    DELETE FROM entity WHERE dataset_ids = '{}';
    DELETE FROM entity_relationship WHERE dataset_ids = '{}';
    DELETE FROM event WHERE dataset_ids = '{}';
    UPDATE location SET dataset_ids = array_remove(dataset_ids, gone) WHERE dataset_ids @> ARRAY[gone];
    DELETE FROM location l
    WHERE l.dataset_ids = '{}' AND NOT EXISTS (SELECT 1 FROM entity e WHERE e.location_id = l.id);
    RETURN OLD;
END
$$
""",
]

RESTRICTED_EVIDENCE_FUNCTION = """
CREATE OR REPLACE FUNCTION cipher_restricted_evidence(target text, readable text[])
RETURNS TABLE (kind text, evidence_count integer, dataset_ids text[], dataset_names text[], hidden_dataset_count integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    -- Evidence about an entity held only by datasets outside `readable`: counts and the discoverable
    -- datasets that would grant it, never the evidence itself. Runs as the owner, past row-level security.
    WITH hidden AS (
        SELECT 'mention' AS kind, m.dataset_ids FROM mention m
        WHERE m.entity_id = target AND NOT m.dataset_ids && readable
          -- every dataset holding a mention has a row here, so usually no mention needs reading
          AND EXISTS (SELECT 1 FROM entity_evidence ev WHERE ev.entity_id = target AND NOT ev.dataset_id = ANY (readable))
        UNION ALL
        SELECT 'face', f.dataset_ids FROM face f
        WHERE f.person_id = (SELECT e.person_id FROM entity e WHERE e.id = target) AND f.date_rejected IS NULL
          AND NOT f.dataset_ids && readable
        UNION ALL
        SELECT 'identity_document', d.dataset_ids FROM identity_document d
        WHERE d.person_id = target AND NOT d.dataset_ids && readable
        UNION ALL
        SELECT 'event', ev.dataset_ids FROM event ev
        WHERE EXISTS (SELECT 1 FROM event_participant p WHERE p.event_id = ev.id AND p.entity_id = target)
          AND NOT ev.dataset_ids && readable
        UNION ALL
        SELECT 'relationship', r.dataset_ids FROM entity_relationship r
        WHERE target IN (r.src_entity_id, r.dst_entity_id) AND NOT r.dataset_ids && readable
    ), granting AS (
        SELECT DISTINCT h.kind, x.id, x.name, x.is_discoverable
        FROM hidden h CROSS JOIN LATERAL unnest(h.dataset_ids) g JOIN dataset x ON x.id = g
    )
    SELECT h.kind, count(*)::integer,
           coalesce((SELECT array_agg(g.id ORDER BY g.name) FROM granting g WHERE g.kind = h.kind AND g.is_discoverable), '{}'),
           coalesce((SELECT array_agg(g.name ORDER BY g.name) FROM granting g WHERE g.kind = h.kind AND g.is_discoverable), '{}'),
           (SELECT count(*)::integer FROM granting g WHERE g.kind = h.kind AND NOT g.is_discoverable)
    FROM hidden h GROUP BY h.kind
$$
"""

TRIGGER_SQL: dict[tuple[str, str], list[str]] = (
    {
        ("entity_relationship", "cipher_seed_dataset_ids"): [
            'DROP TRIGGER IF EXISTS cipher_seed_dataset_ids ON "entity_relationship"',
            'CREATE TRIGGER cipher_seed_dataset_ids BEFORE INSERT ON "entity_relationship" '
            "FOR EACH ROW EXECUTE FUNCTION cipher_seed_relationship_dataset_ids()",
        ],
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
        ("entity", "cipher_detail_dataset_ids"): [
            'DROP TRIGGER IF EXISTS cipher_detail_dataset_ids ON "entity"',
            'CREATE TRIGGER cipher_detail_dataset_ids AFTER INSERT OR UPDATE OF dataset_ids, location_id ON "entity" '
            "FOR EACH ROW WHEN (NEW.entity_type IN ('LOCATION', 'SELECTOR', 'GROUP')) "
            "EXECUTE FUNCTION cipher_detail_dataset_ids()",
        ],
    }
    | {
        (table, "cipher_seed_detail_dataset_ids"): [
            f'DROP TRIGGER IF EXISTS cipher_seed_detail_dataset_ids ON "{table}"',
            f'CREATE TRIGGER cipher_seed_detail_dataset_ids BEFORE INSERT ON "{table}" '
            "FOR EACH ROW EXECUTE FUNCTION cipher_seed_detail_dataset_ids()",
        ]
        for table in ("selector", "entity_group")
    }
    | {
        (table, "cipher_unassign"): [
            f'DROP TRIGGER IF EXISTS cipher_unassign ON "{table}"',
            f'CREATE TRIGGER cipher_unassign BEFORE UPDATE OF {owner} ON "{table}" '
            f"FOR EACH ROW WHEN (OLD.{owner} IS NOT NULL AND NEW.{owner} IS NULL) EXECUTE FUNCTION cipher_unassign()",
        ]
        for table, owner in (("face", "person_id"), ("emblem", "entity_id"))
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
    statements = [*SCOPE_FUNCTIONS, *ROLE_SQL, *TRIGGER_FUNCTIONS, RESTRICTED_EVIDENCE_FUNCTION, *LOOKUP_FUNCTIONS]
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
        connection.execute(DDL(LEAKPROOF_SQL.replace("%", "%%")))
        if connection.execute(text("SELECT to_regprocedure('cipher_scope()')")).scalar() is not None:
            return
        for statement in access_sql():
            connection.execute(DDL(statement.replace("%", "%%")))
