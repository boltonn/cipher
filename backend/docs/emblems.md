# Emblems

Logos, crests, seals, patches and flags that identify an **organization** or a **club** group. Mostly found
among the images inside documents ([integration/embedded-images.md](integration/embedded-images.md)): a
letterhead logo is its own embedded image and recurs across every document from one issuer. The design
and the `rag` survey it rests on: [proposals/emblems.md](proposals/emblems.md).

## Model

An emblem is modelled like a **face**: a sighting in one image content, assigned to an owner.

| | Face | Emblem |
|---|---|---|
| Sighting (box in one image, embedding) | `face` | `emblem`: the whole image for a logo file, a box (crop with its own hash and CLIP embedding) on a page, screenshot or photo |
| Owner | person | organization, or a `group` of kind `club` (`OWNER_SQL`) |
| Proposal awaiting review | `face_match` | `emblem_match` (`name` or `appearance`) |
| Reference / avatar | `is_representative` / `is_primary` | same; an analyst's assignment makes a reference emblem |
| Not one | `date_rejected` + `rejection_method` | same ("Not an emblem", also third-party marks such as social-media icons); `automatic` = the vision model found no emblem in that candidate image |

`emblem` is dataset content (RLS by `dataset_ids`, keyed to `image.id`); `emblem_match` holds ids only.
Merging owners moves their emblems and proposals (`_merge.py`). An emblem **never creates a relationship**:
it is evidence that an organization appears in an image.

## Steps

| Step | Command | What it does |
|---|---|---|
| `emblem_detection` | `cipher find-emblems` | Zero-shot CLIP over every image embedding (`tag_scores["emblem"]`, prompts in `emblems.py`) picks candidates: score ≥ `--threshold` (0.5), short side ≥ 32 px, aspect ≤ 6:1, more than two colours; an analyst's `emblem` label overrides either way. The local vision model (`llm` server, pyprompt `emblem` pack) then lists every mark in each candidate with its box, **wordmark** (the words in it) and the organization it names (`suggested_owner`). A mark covering ≥ 70% of the image is the whole image; others are crops (≥ 32 px), and boxes that overlap, or touch and name the same organization (a symbol beside its wordmark), are one mark. Images longer than 600 px get the model's largest image budget (small marks on pages). A candidate with no mark is stored rejected (`automatic`, undoable), so it is not asked again; images already checked are skipped. Needs `embed-images`. |
| `emblem_matching` | `cipher match-emblems` | For unassigned emblems: within `--max-hash-distance` (4 bits) of one owner's reference emblem → assigned (automatic); that close (or CLIP ≥ 0.95) to an emblem an analyst rejected → rejected. Otherwise proposals: **name** (`name_score`: the owner the model recognized 0.9; an owner's whole name or alias, by `entity_name_key` `folded` / `translit` keys, written in the wordmark, scored by how much of it the name covers, a lone word after the start such as "Soccer" in "Rowan Soccer" not counting; the read name plus an institution word 0.8, "Rowan" → Rowan University; a slightly longer name with the read words in order 0.75, "Rowan Soccer" → Rowan Mens Soccer) and **appearance** (CLIP ≥ `--min-similarity` 0.9 to an owner's reference emblems). A re-run replaces its own unreviewed proposals. Re-run after analysts assign emblems; runs after `extract-entities` when both are planned. |

On `rag` (survey, hand-labelled): precision 0.82, recall 0.85 at 0.5 with the rules.

## Review (`/organizations/emblems`, the **Emblems** button on Organizations)

- **Suggestions**: pending proposals, one compact row per look-alike group (copies of one mark) and proposed
  owner, with all four decisions on the row: **Accept** assigns every copy (and rejects their other proposals),
  **Wrong owner** drops the proposal, **Different owner…** (a dropdown of organizations and clubs, closest
  names first) and **Not an emblem**. Clicking the owner (or "+N") opens a side panel beside the list (its
  emblems, other names, a link to its full page) where the copies can be ticked: decisions apply to the
  ticked copies, and **Separate** moves them out of the group. The amber "Reads …" line opens the source file.
- **Unidentified**: unassigned emblems with no owner proposed, grouped into look-alike marks (CLIP ≥ 0.95 or dHash ≤ 6 bits; 0.9 chained unrelated small icons into one group),
  most-seen first. "N look-alike images" opens the group beside the list to tick images, decide on just those,
  or **Separate** them (undo in the toast): `emblem.look_alike_group` keeps separated emblems grouped only
  with each other (migration 0127). Each row has **Assign to…** (starting from the name read in the mark), **Create organization** (or club) and **Not an emblem**. There are no
  unnamed organizations: a mark is named when someone creates its owner, which then belongs to every dataset
  the emblems were found in.
- **Assigned** / rejected, with undo. An owner's page lists its emblems; its primary emblem is its avatar.

API: `GET /emblems`, `/emblems/unidentified`, `/emblems/suggestions`, `/emblems/matches`, `/emblems/avatars`
(`{owner: emblem id}`), `/emblems/{id}/thumbnail` (just the crop);
`POST /emblems/assign | unassign | reject | unreject | separate | regroup | matches/review | {id}/primary`.

## Not built

Asking the model about every photo (not only CLIP candidates) for patches, flags and vehicle markings,
and the patch-on-person membership suggestions it would feed. The vision model already boxes marks in the
photos and pages it is shown; what is missing is choosing which photos to show it, at ~1-2 s each.

## Fixing boxes in the file viewer

An image's View has an **Emblems** toggle (beside text regions and license plates). It boxes each emblem found
in the image, labelled with its owner or the words read in it (amber: the image model's box; primary: an
analyst's). Click a box to **Adjust box** or say **Not an emblem**; **Draw emblem** boxes a mark the model
missed. A redrawn or drawn box gets a new crop and hash at once (`PUT /emblems/{id}/box`, `POST /emblems`);
its CLIP embedding is cleared and filled by the next `find-emblems`, after which `match-emblems` matches it.
Opening an emblem's file from the Emblems page shows the layer with that emblem selected.

Drawing or redrawing a box marks the model's unassigned boxes that lie inside it (80% of their area) as not
an emblem: they were parts of the mark (one logo split into letter tiles). That rejection is the machine's,
so it doesn't make `match-emblems` reject look-alikes. When text regions and emblems are both shown, the smaller box
is on top wherever boxes overlap, whichever layer it belongs to: click the lettering for its text region, anywhere
else in the mark for the emblem. Emblem boxes are dashed with a shield on their label; text regions are solid.
