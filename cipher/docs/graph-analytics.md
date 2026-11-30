# Graph analytics and whole-dataset visualization

Status 2026-11-22: `pygraph`, `cipher graph-analytics` (communication projection), `GET /graph/overview`, the `/graph` → Whole dataset view, and the Neo4j adapter + `cipher sync-graph` are built. 2026-11-23: tested against a live `neo4j:5` container (local, `NEO4J__*` in `.env`): rag syncs in 17 s (37,708 nodes, 9,207 edges) and traversals match Postgres edge for edge, including roll-up and role-address hiding; at this size Neo4j is no faster (15–290 ms against 8–90 ms). Not yet: other projections, GNN embeddings, embedding-based classifiers, cuGraph, the Arrow point map. Goal: see a whole dataset as a graph (entities, selectors, emails,
events, faces, places) and run community detection, graph embedding, classification, link
prediction and outlier detection over it. Results must land where search, filters, the agent and
the UI already look.

## 1. What exists today

| Piece | Where | Note |
|---|---|---|
| Graph source of truth | Postgres `entity`, `entity_relationship`, `mention`, `selector`, `face_match`, `event_participant` | Review state and provenance live here. |
| Graph interface | `GraphRepository` (`libs/cipher-datastores/.../base/graph.py`) | `neighbors`, `traverse`, `top_connections`, relationship CRUD. One adapter: `PostgresGraphRepository`. |
| Browser graph | `/graph`: sigma v3 + graphology (Louvain, ForceAtlas2, shortest path) | Layout is computed in the browser, so it only scales to seed-centred subgraphs. |
| Hosts | `docs/pipeline-runner.md` §2 | Web + API host, CPU workers, GPU host, Postgres, S3. Workers only connect *out*. |

## 2. The graph we analyse

One **heterogeneous graph** is stored. Each algorithm runs on a **projection**: a derived,
single-purpose graph built at export time.

| Projection | Nodes | Edges (weight) | Used for |
|---|---|---|---|
| `communication` | person, organization | `emailed` (directed, message count, first/last date) | communities, centrality, temporal outliers |
| `co_mention` | entities | mentioned in the same chunk (count) | topical communities, link prediction |
| `selector` | entities + selectors | `has_selector` | shared-selector outliers, resolution signals |
| `full` | every node type | every edge type, typed | heterogeneous embeddings (GNN) |

Excluded by default: role mailboxes, files with promotion/spam source tags, rejected
matches, and provisional entities unless asked for. Without these filters, newsletters
dominate every centrality score.

## 3. Analytics step

`cipher graph-analytics --dataset <name> [--projection communication] [--algorithms ...]`, a
reusable pipeline step (add it to `docs/cli.md`) backed by a standalone `analytics/pygraph`.

**Split between packages:**

| Package | Owns | Knows about the database? |
|---|---|---|
| `analytics/pygraph` | Pure functions: edge table (Arrow) in → per-node scores, communities, embeddings, positions out. igraph/`leidenalg` by default, `pygraph[gpu]` extra for cuGraph, `pygraph[gnn]` for PyG. Thin FastAPI app (`POST /communities`, `/embed`, `/layout` on an uploaded edge list) for standalone use, like the other analytics. | No |
| `cipher-orchestration` | The `graph-analytics` step: builds the projection, runs `pygraph` in-process (via `ensure_stage_env`), writes the results back, records the run. | Yes |
| `cipher-datastores` | Projection export query and result write-back on the graph repository. | Yes |

A graph step reads the whole projection at once, unlike the per-file steps, so it has one
`enrichment_run` per dataset and projection, not per-file `enrichment` rows. Pool: `cpu` by
default; `gpu` when `--engine cugraph` or a GNN is chosen.

1. **Export.** `COPY` the projection's edges out of Postgres to Arrow/parquet. Even 50M edges is
   a few GB, so the step works on remote hosts without touching the API.
2. **Compute in memory.** igraph / `leidenalg` on CPU; cuGraph on the GPU pool. No graph
   database involved.
3. **Write back** to one JSONB column, `entity.graph_metrics` (migration 0059), keyed
   `<projection>:<dataset_id>` so an entity seen in several datasets keeps each dataset's results
   apart (`NodeMetrics`: community, parent community, is_peripheral, PageRank, betweenness,
   coreness, in/out counts, x/y, outlier score + reasons). The run is an `enrichment_run` row
   (`graph_analytics`), which dates the results. Embeddings are computed for outlier scoring but not stored yet.

**One-contact nodes.** In a mailbox dump most addresses only ever wrote to one busy mailbox
(rag: 3,406 of 4,580 nodes). They are marked `is_peripheral`, left out of Leiden, layout and
outlier scoring, and take their contact's community and a spot next to it. The view hides them
unless asked.

| Goal | First pass | Later |
|---|---|---|
| Communities | Leiden, hierarchical | Temporal communities (per quarter) |
| Importance / brokers | PageRank, sampled betweenness, k-core | |
| Embedding | FastRP or node2vec | PyG GraphSAGE / HGT with Jina + CLIP vectors as node features |
| Classification | Classifier on embeddings, labels from existing review decisions (role mailbox, org category, relevance judgments, tags) | GNN node classification |
| Link prediction | Embedding similarity → suggested relationships and resolution candidates (reviewed like any other suggestion) | |
| Outliers | Ego-network features (OddBall) + isolation forest; bursts of new contacts | |
| Layout | Server-side: ForceAtlas2 (cuGraph) or sfdp (graph-tool), or UMAP of the embeddings | |

Model outputs are AI/ML: shown in the annotation colour, and every number can be explained
from its features.

## 4. When the GPU is not on the app host

Nothing in this design needs the GPU and the API on the same machine:

```
 browser ──HTTP──▶ web + API host ──SQL──▶ Postgres ◀──SQL (COPY out, UPDATE back)── GPU host
   │                (serves stored                                cipher worker --pool gpu
   │                 columns + layout)                            runs graph-analytics
   └─ renders with the *viewer's* GPU (WebGL)
```

- The heavy work is a batch step on whatever host has a GPU. The API only serves stored results.
- **Rendering uses the browser's GPU, not the server's.** A remote GPU host never affects drawing
  speed. What matters there is having precomputed positions and a compact wire format.
- The step also runs on the `cpu` pool (igraph/Leiden handle millions of edges on CPU in minutes).
  The GPU pool is a speed-up, needed only for GNNs and very large layouts.

## 5. Visualization tiers

The whole-dataset view is a **map**, not a hairball: aggregate first, then let the user drill in.

| View | Library | Scale | Data |
|---|---|---|---|
| Community overview (communities as nodes, weighted edges) | sigma (existing) | hundreds–thousands | `GET /graph/communities` |
| Community / neighbourhood detail | sigma (existing), stored positions, no in-browser layout | ~100k nodes / few 100k edges | `GET /graph/layout?communityId=` |
| Whole-dataset point map (colour by community / anomaly, brush to select → open detail) | **cosmos.gl** (`@cosmograph/cosmos`, WebGL force layout + render), or **deck.gl** `ScatterplotLayer`/`LineLayer` with stored positions | millions of points | Arrow binary (`application/vnd.apache.arrow.stream`), not JSON |

Pick cosmos.gl when the browser should settle or refine the layout live; pick deck.gl when
positions are always precomputed (it is also the better base for map-like overlays). Graphistry
is the commercial turnkey option if self-hosting rendering ever becomes the bottleneck.
JSON tops out around 100k nodes; past that, typed arrays (ids, x, y, community, score)
are what keep loading fast.

## 6. Optional Neo4j graph store

Decided: Neo4j is supported as an **optional** store, off by default. Postgres alone stays a
complete deployment.

### Shape

- **Postgres stays the source of truth.** Review state, provenance, resolution and every write
  live there. Neo4j is a read model rebuilt from it at any time.
- **`Neo4jGraphRepository(GraphRepository)`** in `cipher-datastores` under `neo4j/`, behind a
  `cipher-datastores[neo4j]` extra (official async `neo4j` driver). It implements the reads
  traversal edge lookups (`_stored_edges`, behind `neighbors` / `traverse`) in Cypher and
  inherits everything else from `PostgresGraphRepository` (writes, node details, event
  participation, `top_connections`, `list_relationships`), so results match edge for edge. The API, agent tools and frontend don't change.
- **Settings:** `DATASTORE__OVERRIDES='{"graph": "neo4j"}'` picks Neo4j through the shared datastore
  registry (`docs/elasticsearch-read-model.md` §3); the connection is `NEO4J__URI`, `NEO4J__USERNAME`,
  `NEO4J__PASSWORD`, `NEO4J__DATABASE`. If the graph is on `neo4j` and the extra or server is missing,
  startup fails with an error naming what to install.
- **Sync:** reusable `cipher sync-graph [--dataset] [--rebuild]`. It upserts nodes and edges
  changed since the last `date_updated` watermark, and sweeps deletes and merges
  (`fold_entity`, rejected matches) so Neo4j never shows something Postgres removed.
  Re-runnable; `--rebuild` drops and reloads. Run it as the last step of the pipeline and after
  review sessions. Change-data capture (logical replication → Debezium) is a later upgrade if
  lag ever matters.
- **Graph model in Neo4j:** labels = entity types (`:Person`, `:Organization`, `:Place`,
  `:Selector`, `:Email`, `:Event`); relationship types = `relationship_type` values (`EMAILED`,
  `HAS_SELECTOR`, `MEMBER_OF`, ...); `id`, `dataset_id` and the analytics columns from §3 copied
  as properties. Same vocabulary as `docs/glossary.md`.
- **Analytics:** `graph-analytics` keeps one code path (`pygraph`) whichever store serves reads.
  It exports from Postgres and writes back to Postgres; `sync-graph` copies the results across.
  Running Neo4j GDS in place is possible later, but it would be a second implementation of
  the same algorithms.

### When to turn it on

Stay on `postgres` while:

- Analytics stay batch (they do: every algorithm above reads the whole projection anyway).
- Interactive traversal (`neighbors`, 2–3 hop `traverse`, paths) stays within latency over
  `entity_relationship` with the right indexes. Expect this to hold into the tens of millions of edges.

Turn on `neo4j` when:

- Interactive multi-hop or path queries over 10M+ edges regularly miss ~1s, even after indexing
  and partitioning by dataset (`docs/dataset-partitioning.md`).
- Analysts want ad-hoc pattern queries ("A emailed someone who shares a phone with B") that are
  awkward in SQL.
- Many concurrent users running traversals load the primary.

The cost of turning it on is sync lag and a second service to run, so for smaller
deployments the default stays `postgres`.

### Alternatives considered

| Option | Fit | Watch |
|---|---|---|
| Apache AGE (Postgres extension) | Cypher with no new store, no sync | Slower than native graph DBs on deep traversals; check extension availability on managed Postgres |
| Neo4j | Most mature; GDS library runs Leiden/FastRP/node2vec in place | Community edition: no clustering, GDS capped at 4 cores; Enterprise is licensed |
| Memgraph | In-memory, Cypher-compatible, MAGE algorithms incl. cuGraph | Graph must fit in RAM |
| cuGraph (+ Dask for multi-GPU) | Analytics only, not a database | Already the GPU option in §3 |

The analytics step in §3 stays the same either way. It exports from whichever store holds the
projection, and results go back to Postgres so filters and search keep working.

## 7. Groups and relation layers (decided 2026-11-22)

### `group`: a fifth entity type

A set of participants with somewhere to send to. **Not** an organization: a Slack or Telegram
channel, a mailing list or a shared mailbox has no legal or org-chart existence. In the ontology
an organization *is a* kind of group (people belong to both through `member_of`), so anything
written for groups (members, suggestions, layers) covers organizations too. Storage stays split
like every entity type: `entity` row + a 1:1 detail table. `organization` keeps its own table,
hierarchy and pages; `group` gets a `group` detail table.

| `group_kind` | Example | Identified by |
|---|---|---|
| `mailing_list` | `team-all@corp.com` | `has_selector` -> email address |
| `shared_mailbox` | `info@` read by several people | `has_selector` -> email address |
| `chat_group` | WhatsApp / Telegram / Signal group, private Slack channel | `has_selector` -> app handle / chat id |
| `broadcast_channel` | Telegram channel, Slack announcement channel | same |
| `analyst_set` | A set an analyst saved (e.g. from a community) | none |

Terminology: **group** is this entity. The NER review unit stays **name group**, always said in
full. **Community** stays model output (`graph_metrics`), recomputed each run; a community
becomes a group only when someone saves or accepts it.

**Built (2026-11-22):** `EntityType.GROUP`, the `entity_group` detail table (migration 0062,
`GROUP` is reserved in SQL), `MailingList.from_headers` (cipher-schemas; pyparse fills
`EmailMetadata.mailing_list`), and `mailing_lists.py`, run at the end of every
`extract-relationships`. It creates one `mailing_list` group per normalized `List-Id` (GitHub
gives every thread its own reply address, and Meetup spells one `List-Id` two ways), adds
`has_selector` group -> list address and `member_of` from posters who resolve to one person.
Emails parsed earlier get their list headers read from the file once and written back.
rag: 12 lists (9 GitHub repositories, a Google Group, groups.io, Meetup). Explore and
`graph-analytics` roll the list address up to the group automatically.

Not built yet:
- Relayed senders (built 2026-11-23): services that post under their own address put the poster
  in the display name (`"Alex Haag via FXA Sports" <mailer@leagueapps.com>`,
  `"Martin Goodson (Meetup)"`). `split_relayed_name` (cipher-schemas) keeps only the poster's
  name, on field path `header.from.relayed` so it never pairs with the service's address
  (migration 0064 repaired existing mentions). Once that name resolves to a person,
  `extract-relationships` adds them as a member of the list. Still open: an `emailed` edge from
  the poster rather than the service, and digests (Google Groups "Abridged"), which name no
  poster at all.
- Suggested groups, saved analyst sets, and a group page with its member table.

### Edges

- `member_of`: person -> group (and -> organization, as today).
- Channel edges stay selector -> selector (ontology rule since 2026-11-23): `emailed` sender ->
  list address, `messaged` sender -> chat id. The group is reached through its `has_selector`,
  so the graph roll-up draws that traffic as the group at read time. One message to a
  200-person chat is still one edge, not 200, so recipient cliques no longer drown the
  communities. Projections decide how to spread a group edge to members (e.g. weight / group size).
- `has_selector`: group -> its address / handle.

### Where groups come from

1. **From the data** (created directly): an email with `List-Id`, `List-Post`, `Mailing-List`,
   `Precedence: list` or Google Groups headers, an exported chat with its member list.
   `extract-relationships` then points those emails' `emailed` edges at the list instead of
   the individual recipients (`--rebuild` re-derives existing datasets).
2. **Suggested** (amber, accept / reject like resolution): an address owned by several people;
   the same recipient set recurring (12 people cc'd together 40 times = an informal list);
   a community opened as a table and saved.
3. **Analyst sets**: saved directly from a selection or a community table.

### Relation layers

Edge types mean different things and should not be flattened:

| Layer | Types | Character |
|---|---|---|
| Interaction | `emailed`, `messaged`, `called`, `paid` | weighted, dated, directed; selector -> selector |
| Address book | `has_contact` (planned) | static, weak; waits for a source that names the book's owner |
| Affiliation and ownership | `member_of`, `employed_by`, `sub_org_of`, `owns` | membership, org units, ownership |
| Identity | `has_selector` | the selectors an actor uses |
| Family | `family_of` | stated personal ties |
| Co-occurrence | `appears_in_photo_with` | statistical, not walked by default |
| Places and events | `located_in`, `participant_in` | where, and who took part |

Projections become stacks of layers. Communities use multiplex Leiden
(`leidenalg.find_partition_multiplex`) with a weight per layer, so "called 30 times" outweighs
"is in their contacts". Relation-aware embeddings (R-GCN / HGT, or knowledge-graph embeddings
such as RotatE) come later for link prediction and role classification. The phone layers
(`messaged`, `called`, `has_contact`) are planned in the schema before any producer exists.

**Built (2026-11-23): owner suggestions from shared contacts.** At the end of `graph-analytics`,
`suggest_selector_owners` proposes `has_selector` person -> address for addresses nobody owns
(candidates, method `shared_contacts`, reviewed on the entity page). It compares the address's
contacts (rolled up to owners) with each person's: rare contacts weigh more (a newsletter or the
mailbox owner talks to everyone), a person whose address ever shared an email's headers with the
candidate is ruled out (one person's two addresses are almost never on the same email;
co-recipients are), and so is one whose name the address contradicts (`first.last@` local part
or header display name sharing no word with them). One person must clearly lead (1.5x the
runner-up). First version on rag: precision 100% but recall low (1 of 9 hidden known addresses
recovered, `scripts/eval_selector_owners.py`): in one person's mailbox most addresses only ever
talk to that person. Enron, with many mailboxes, is the real test. Graph embeddings are not used
yet.

**Built (2026-11-23): saved groups steer communities.** `graph-analytics` reads every
`analyst_set` group of the dataset (`saved_group_members`) and starts Leiden from them as fixed
memberships (`AnalyzeConfig.fixed_groups`, `leidenalg.Optimiser` with `is_membership_fixed`):
their members always share a community, which others may join, so a correction survives the
next run instead of being overwritten. Such nodes carry `fixed_group_id`. A one-contact member
goes where its group is. The overview reports `changesSince` (relationships added or changed
since the last completed run) and `pendingRunStatus`; admins get **Recompute**, which queues a
`graph_analytics` run-plan step (a follow-up step that may also be queued alone) for
`cipher worker`.

**Built (2026-11-23): Save as group and distribution lists.** `POST /entities/groups` makes an
`analyst_set` group from a list of entities (people only become members; `member_of` evidence
`saved_community` / `analyst_set`), used by **Save as group** on a selected community (Whole
dataset → Communities) and on a ctrl-click selection in Explore. `extract-relationships` turns
every `dl-…` / `dl_…` address (the usual Exchange naming) into a `distribution_list` group
named after the display name senders used, with `has_selector` to the address; members stay
unknown. Next for members: the mailbox a copy sits in (`X-Folder` / `X-Origin` in PST
exports), once that mailbox's name resolves to a person.

**Built (2026-11-23): copied together.** The first second layer is derived, not stored: two
recipients (To / Cc) of the same email, each email adding 1 / (recipients − 1) to the pair and
emails over `--max-recipients` (50) adding nothing, so a three-person thread outweighs an
all-staff announcement. Storing it as edges would be one row per pair per email (1,225 for an
email to 50 people). `graph-analytics` builds it from the header mentions
(`copied_together_edges`), fits communities to both layers with multiplex Leiden
(`--copied-together-weight`, 0 turns it off), and uses their sum for betweenness, coreness,
layout and embeddings; PageRank and sent / received stay on direct email. The Whole dataset view
still draws only direct-email lines. On rag it adds 13,220 pairs and grows the core (nodes with
two or more contacts) from 562 to 943. This replaces "suggest recurring recipient sets as
groups": teams show up as communities, and **Save as group** turns one into a group.

## 8. Order of work

1. Get `rag` back into the live DB. It is in `~/data/cipher/backups/cipher-pre-runner-test-20261012-1607.dump`
   (9.2k relationships), but not in the current `cipher` database (recreated 2026-10-23); it
   needs migrations from that dump's revision to head after restore.
2. `analytics/pygraph` + `graph-analytics` on the `communication` projection: Leiden +
   PageRank + FastRP + server layout, written back as columns.
3. Community overview + stored-position detail view in the existing sigma page.
4. Optional Neo4j: `Neo4jGraphRepository` + `sync-graph` + `graph` on `neo4j` in `DATASTORE__OVERRIDES` (§6).
   Independent of 2–3, can land in either order.
5. Outlier scores and embedding classifiers, shown in the annotation colour with explanations.
6. Whole-dataset point map (cosmos.gl or deck.gl) over Arrow.

## 9. Open questions

- Per-dataset or across selected datasets (`user.selected_dataset_ids`)? Cross-dataset communities
  need canonical entities, which resolution already provides.
- Recompute on demand or after resolution changes? Leiden output isn't stable between runs, so
  `community_id` labels need matching across runs (largest overlap) to avoid reshuffling the UI.
- Which review decisions count as training labels for the classifiers.
