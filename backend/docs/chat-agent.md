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

| Tool | Does |
|---|---|
| `describe_data` | orientation: file kinds, what isn't searchable yet (no text, OCR pending, archives not unpacked), content dates, top people, mail flows, places, identifiers |
| `browse_folders`, `find_files` | folder tree with counts; files by name, folder, kind, extension, date |
| `search_passages` | keyword / semantic / hybrid search with entity, correspondence and date filters. An empty query browses newest first. Promotions / social / forums mail and spam are left out by default (`include_promotions_and_spam`); Gmail's "updates" tab stays in (bills, itineraries, security codes). Returns `openAll` |
| `read_file` | a file's text, or the window relevant to a query |
| `count_emails` | distinct-message counts by sender, recipient, correspondent or period |
| `find_entity`, `find_person`, `entity_profile`, `entity_mentions`, `related_entities`, `top_connections` | the knowledge graph |
| `explain_entity_resolution` | why a mention resolved (or didn't) |
| `find_events`, `search_images` | events by date, participant, type, title; CLIP image search |
| `propose_selector_links`, `propose_entity_merge` | pending suggestions for an analyst |
| `ask_user` | a check-in question, answered in the browser |
| `list_datasets` | the datasets in scope |

**Tools follow the data.** The dataset profile is loaded once per turn and tools that can't return
anything are hidden (no email → no `count_emails`; no images; no events). Entity follow-up tools appear
once an entity has turned up. Enum docstrings are stripped from tool schemas to save context.

The conversation's dataset scope applies to every read, including knowledge
([access-control.md](access-control.md)).

## 2. Check-ins: Guided and Auto

A toggle by the input sends `autonomy`:

- **Guided** (default): when the first search of a turn matches more than ~50 files, the tool returns a
  check-in note and every tool except `ask_user` pauses until the agent asks the analyst how to go on
  (read the top few, narrow, or open the list in search). Prompting alone wasn't enough; the pause is
  enforced in the tools. An answered `ask_user` resumes with the page's settings (scope, model, marks).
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
  fixed prompt is ~6.4k tokens at the start of a conversation.

## 5. Evaluation

`scripts/benchmarks/eval_agent.py` runs the agent in-process against the local LLM on a fixed question set and
records the tool trace, latency, repeat-guard hits and crashes. Questions are written before tuning and
kept apart from the prompt. Covered so far: orientation, broad sweeps ("anything about loans"), needles
(credentials), periods ("trips in 2015"), structure ("most important people"), on `rag` plus the
synthetic `org-chart-demo` and `signatures-demo`.

## 6. Not built

Showing the agent's searches as filters the analyst can edit and re-run; faces of a person and places as
agent tools; storing relevance judgments; chat history across devices (conversations live in the
browser).
