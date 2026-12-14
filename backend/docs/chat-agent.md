# Chat agent

The `/chat` assistant: a **generic research loop** over the selected datasets. No question → tool
recipes: it searches, reads, judges and answers, and the tools themselves carry the help (sensible
defaults, notes in their results, hiding when the data has nothing for them). Code:
`api/src/cipher/api/agent/` (`core.py` prompt and loop, `tools.py`, `provider.py` model settings,
`citations.py`).

Principles:

- **Recall is visible.** Under every answer: searches run, files matched, files read, and **Open all in
  search** with the exact search the agent ran.
- **The agent proposes, the analyst decides.** Merges, selector links and resolutions are pending
  suggestions; tags are applied by the analyst.
- **Stated vs inferred.** "A promo email mentions a 2015 tour" is not "they went on the tour".
- **Never assume an owner or custodian.** Datasets are arbitrary dumps; ownership only from evidence in
  the files.
- **Degrade, don't die.** A failed tool call comes back to the model as a note; it never ends the turn.

---

## 1. Tools

Named by what they search or open:

| Tool | Does |
|---|---|
| `describe_data` | orientation: datasets, file kinds, what isn't searchable yet (no text, OCR pending, archives not unpacked), content dates, top people, mail flows, places, identifiers |
| `search_text` | what documents and emails say: keyword / semantic / hybrid, with people, correspondence, date and tag filters. An empty query browses newest first. Promotions / social / forums mail and spam are left out by default (`include_promotions_and_spam`); Gmail's "updates" tab stays in (bills, itineraries, security codes). Returns `openAll` |
| `search_files` | files by name, folder, kind, extension, file date; with a folder (or nothing) also that folder's subfolders with counts |
| `search_entity` | people, orgs, places and identifiers by name or value, with the name as written (`nameGroup`) and unlinked addresses. Several different entities with the name → `choices` for `ask_user`; one entity split in two (nearly the same name twice) → `sameEntityIds`, used together, with a merge offered |
| `search_graph` | from entities: strongest connections (all-time weights), who emails whom in a period (distinct-message counts), or unweighted links (`member_of`, `participant_in` to events added to the graph, ...) as nodes and edges |
| `search_events`, `search_images` | events by date, participant, type, title; CLIP image search |
| `read_file`, `read_entity` | a file's text (or a span); an entity's profile with top mentions |
| `timeline` | emails or events per day / month / year, with people, direction, type and date filters (the data behind charts, see [proposals/agent-ui.md](proposals/agent-ui.md)) |
| `propose` | a merge or an address link, filed for the analyst to review; changes nothing |
| `ask_user` | a question answered in the browser: plain next steps, or `{label, detail, id}` choices (one or several) whose `ids` come back to the agent |

**Tools follow the data.** The dataset profile is loaded once per turn and tools that can't return
anything are hidden (no images → no `search_images`; no events → no `search_events`; neither email nor
events → no `timeline`). Enum docstrings are stripped from tool schemas to save context. Keep
`cipher profile-dataset` current: `describe_data` and the routing eval read the profile, and a stale one
cites entities that resolution has since removed.

The conversation's dataset scope applies to every read, including knowledge
([access-control.md](access-control.md)).

## 2. Check-ins: Guided and Auto

A **Mode** menu by the input (with an info hover explaining both) sends `autonomy`:

- **Guided** (default): when the first search of a turn matches more than ~50 files, or a name matches
  several different entities, the tool returns a check-in note and every tool except `ask_user` pauses
  until the agent asks the analyst how to go on (read the top few, narrow, open the list in search, or
  which person they mean). Prompting alone wasn't enough; the pause is enforced in the tools. An answered
  `ask_user` resumes with the page's settings (scope, model, marks). One check-in per turn.
- **One entity split across entries** (`Wexley, Greg` / `Gregory C. Wexley`: names that agree strongly,
  found by `search_entity` or `read_entity`): in Guided the agent asks which entries are the same, with
  each entry's addresses and a link that opens it in a new tab (the card takes the link from the tool's
  `choices`, since a model may drop it when it copies them). After the analyst ticks some, the look-alike
  lookup returns only the ticked ones; their selectors are counted as the person's and the entries are
  cited. In Auto the agent counts them as one and offers a merge. Only one question per step: a second
  `ask_user` in the same step is skipped and hidden.
- **Auto**: asks only when two readings would give different answers (e.g. two people behind one name).

## 3. Relevance judgments

Each cited source's hover card has **Relevant** / **Not relevant**. The marks travel with every later
message (`relevance`) and go into the agent's instructions ("more like these, not those"). A bar above the
input tags the relevant sources' files in one go (`POST /files/tag`, as the analyst). The conversation
and marks live outside React, so leaving the page (e.g. **Open all**) doesn't lose them. Marks are not
stored: see [proposals/relevance-judgments.md](proposals/relevance-judgments.md).

## 4. Models and serving

The server owns the model key (`LLM__*`); `GET /chat/config` lists selectable models and whether the
server can run each without a client key. The default local model is pyvllm's `llm` (Gemma 4 E4B, the production model; Qwen was dropped 2026-12-10).

Lessons that shaped the setup:

- **vLLM strict tool calling must be off** in pyvllm's `llm` env. With it on, the `qwen_3_coder` grammar
  only accepts parameters in schema order; Qwen writes `date_from` before `query`, so `query` was silently
  cut and the agent looped on empty searches.
- Thinking is on with a 1k-token cap per step and Google's recommended sampling (temperature 1.0,
  top_p 0.95, top_k 64), and earlier turns' reasoning is not
  re-sent (`provider.py`).
- A context budget counts this turn's reasoning and compacts citations (`core.py` `fit_context`); the
  fixed prompt is ~6.4k tokens at the start of a conversation. The budget comes from the serving model's
  context window (Gemma's 24,576 is set in `provider.py`), so it trims on Gemma and never on Claude.
- Built-in pydantic-ai capabilities (`build_agent`): `RetryOnModelErrors` (empty turns, overload, dropped
  connections), `CompactionThreshold` + `NativeCompaction` (Claude 5.x summarizes server-side near the end
  of its window; other models skip it), and `_ToolGuard`, a capability around every tool that holds tools
  called alongside a question to the analyst, releases the DB session and turns a crash into a `ToolFailed`
  result the model works around. Our trimming stays a history step, not a compaction: the browser sends the
  whole conversation back each turn, and an app-written compaction summary would mark everything before it
  as replaced.

## 4b. Attached files

The analyst can attach files to a message (the composer's + button, drop or paste): images, documents,
tables and emails, up to 15 MB each. They stay with that chat only and are never added to a dataset.

- Each file is typed like an ingested one (filetyper's `MagicNumberFilterTyper`: magic bytes, then the
  name's extension), and `agent/attachments.py` reads it by `filetype_group` / `filetype`: `document`s
  with kreuzberg, `email`s as header lines plus body (pyparse), `table`s as one markdown table per sheet
  (pytabular), images as themselves. Readings are cached by content (32 files per API process).
- **Scans.** Image-only PDF pages (`pyocr.pages.unreadable_pages`), Office files that are only pictures and
  photos of pages are read by OCR (Indra OCR, CPU, 4 worker processes in the API, at most 50 pages). A model
  that sees images also gets the scanned pages themselves, up to 10 per file, as JPEG (TIFF, HEIC and
  other pictures providers don't take are converted). The local Gemma server takes one image per request,
  so only the latest picture is shown there; the rest reach it as OCR text.
- **How much up front.** Like a normal chat app, files go into the model's context, in memory: nothing is
  embedded or stored. Attached documents share a fifth of the model's context window, capped at 400,000
  characters (whole documents for Claude, GPT and Gemini; about 11,000 characters for local Gemma), cut at a
  line end with a note saying where it stopped. `read_attachment(number, start_offset)` (offered only when
  something is attached) reads on 6,000 characters at a time, repeating a table's header rows. Reading stops
  at 2,000,000 characters. Files are resent every turn, so Claude runs with `anthropic_cache` (OpenAI and
  Gemini cache repeated prefixes themselves).
- **Citations.** The model cites `[attachment N, page P]` (PDF text carries `[Page P]` marks) or
  `[attachment N]`; the answer turns these into chips that open the file from the bytes the chat holds (a PDF
  at that page, a picture whole, other types to download).
- **In the conversation.** Documents show as Kokonut's AI Attachment card (`components/kokonutui/ai-attachment.tsx`,
  recoloured): "Reading …" while the reply hasn't started, then "Read N pages"; pictures as thumbnails.
- **Before sending.** `POST /chat/attachments/preview` (with the chat's `model`) reads a picked file and returns an
  `AttachmentReading` (filetype, filetype group, characters, how many go up front for that model, scanned pages,
  whether it's readable, notes);
  the composer chip shows it ("84k chars · read in parts", "6 scanned pages", "Can't be read") with the
  detail in a tooltip, and the reading warms the cache for the message. Files chat can't read (archives,
  audio, video, over 15 MB) are left out of the message with a toast.
- **Better as a dataset.** Archives, audio, video, files over 15 MB and text over 300,000 characters get an
  "Add as dataset" link on their chip: `POST /datasets/uploads` stores the files under
  `UPLOADS_URI/<dataset id>/`, makes the uploader the first member and queues a staging plan; analytics
  are picked on the dataset's processing page.
- The browser sends each file inline as an AI SDK file part, with its name as the pydantic-ai identifier
  and its filetype under `providerMetadata.cipher` (for the chip in the conversation). It resends them with
  the history on every turn; nothing is stored server-side.
- `search_faces(attachment=N, face=K)` (offered only when an image is attached) finds the people in an
  attached photo. Faces are numbered left to right and each is searched on its own (face match threshold
  0.61, one match per image), so several people are never mixed up; the result lists each face with its
  position, how many photos it's in and the matched people with their entity ids, for `read_entity`.
  With several faces and a question about one person, the agent asks which face.
- `search_images(attachment=N)` finds look-alike pictures (CLIP similarity 0.8): same scene, document or copy.
- Face citations carry the file to open but no image hash, and step labels and answers never show ids.

## 5. Evaluation

`scripts/benchmarks/eval_agent.py` runs the agent in-process against the local LLM on a fixed question set and
records the tool trace, latency, repeat-guard hits and crashes. Questions are written before tuning and
kept apart from the prompt. Covered so far: orientation, broad sweeps ("anything about loans"), needles
(credentials), periods ("trips in 2015"), structure ("most important people"), on `rag` plus the
synthetic `org-chart-demo` and `signatures-demo`.

`scripts/benchmarks/eval_agent_routing.py --dataset <id> [--model <model>]` checks that 15 question kinds
reach the right tool with the right arguments. Names, an address and a year are filled in at run time from
the dataset's profile, never written in the script. 2026-12-12 on `rag` with Gemma 4 E4B: 14/15 (the miss
reaches connected people through `search_graph` then `search_text` instead of `connected_hops`).

## 6. Not built

Showing the agent's searches as filters the analyst can edit and re-run; faces of a person and places as
agent tools; storing relevance judgments; chat history across devices (conversations live in the
browser).
