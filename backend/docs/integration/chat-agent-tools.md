# Chat agent tools: integration notes

**Built** 2026-12-12. How it works: [chat-agent.md](../chat-agent.md) §1-2, plan in
[proposals/agent-ui.md](../proposals/agent-ui.md).

## What it adds
The chat agent's 21 tools become 12, named by what they search or open: `describe_data`, `search_text`,
`search_files`, `search_entity`, `search_graph`, `search_events`, `search_images`, `read_file`,
`read_entity`, `timeline`, `propose`, `ask_user`. When a name matches several different entities the
agent shows the analyst choice cards (one or several) whose ids come back to it; an entity split in two
(nearly the same name twice) is searched as one, with a merge offered. pydantic-ai goes to 2.80.0.

## Requires in the target
The chat agent from [chat-agent.md](../chat-agent.md) (`api/src/cipher/api/agent/`, `features/chat/`) with
Guided / Auto check-ins, `cipher-names` (`compare_names`, `Level`), the graph repository
(`top_connections`, `neighbors`, `traverse`), `MentionRepository.count_emails`,
`EventRepository.calendar_events`, `EntityRepository.owned_selectors`.

## Data model
None.

## Files
- **API** `api/src/cipher/api/agent/tools.py`: rewritten tool set. Renames: `search_passages` →
  `search_text`, `find_files` + `browse_folders` → `search_files` (subfolders when given a folder or
  nothing), `find_entity` + `find_person` → `search_entity` (adds `choices` / `sameEntityIds` via
  `_same_name_groups` + `_choices`), `top_connections` + `related_entities` + the people half of
  `count_emails` → `search_graph` (dates → distinct-message counts; unweighted types → nodes/edges),
  `find_events` → `search_events`, `entity_profile` (+ `entity_mentions`) → `read_entity`, the period half
  of `count_emails` → `timeline` (emails or events), `propose_selector_links` + `propose_entity_merge` →
  `propose(change=merge|link_addresses)`. `list_datasets` folds into `describe_data` (`datasets`);
  `explain_entity_resolution` is dropped from the agent. `ask_user` takes `options: list[AskChoice | str]`
  and `multiple`.
- **API** `agent/core.py`: imports, `INSTRUCTIONS` tool names, registration; `_after_an_entity` removed
  (it hid `read_entity` / `propose` once older results were compacted); `_has_email_or_events` gates
  `timeline`.
- **API** `agent/citations.py`: `person_citation`, `dataset_citation` removed. `agent/deps.py`,
  `routes/chat.py`: `persons` repository removed from `ChatDeps`.
- **Schemas** `interaction/chat.py`: `ChatCitation.count` description.
- **Frontend** `features/chat/components/ask-user-card.tsx`: rewritten (choice rows, multi-select, typed
  `AskUserAnswer {answer, ids}`); `chat-messages.tsx` (`LOOKUP_TOOLS`, `search_text` in
  `collectSearches`, answer type); `app/chat/page.tsx` (`answerQuestion` sends the whole answer);
  `lib/tool-labels.ts` (labels + details for the new names).
- **Scripts** `scripts/benchmarks/eval_agent.py` (stores built like the chat route, `model_id`),
  `eval_agent_routing.py` (rewritten: names filled from the dataset profile at run time).
- **Docs** `chat-agent.md` §1, §2, §5; `proposals/agent-ui.md`.

## Config, services, dependencies
`pydantic-ai>=2.80.0` in `api/pyproject.toml`.

## Order
1. Upgrade pydantic-ai; run `api/tests/test_agent_context.py`.
2. Copy `tools.py`, `core.py`, `citations.py`, `deps.py`, `routes/chat.py` together (names cross-reference).
3. Frontend files; `npx tsc --noEmit`.
4. `cipher profile-dataset --dataset-id <id>` so `describe_data` cites live entities.

## Check it works
- `eval_agent_routing.py --dataset <id>`: 14/15 on `rag` with Gemma 4 E4B.
- In `/chat`, ask about someone by first name only where the data has two different people with it:
  a card lists both with type and addresses; picking one continues with that entity.

## Gotchas
- Old conversations in the browser hold tool parts with the old names; they render with the raw name.
- A stale dataset profile makes `describe_data` cite deleted entities, and the follow-up tools then
  reject those ids.
- `EmailCountRequest.limit` is at most 500: `timeline` asks for 500 periods.

## Plan tool and inline citations (2026-12-12)

- `plan` is a deferred tool like `ask_user`: the browser answers `{searches: PlannedSearch[], instead?: string}` via `addToolOutput`. A history processor (`explain_plan_answers`) rewrites that answer into an instruction for the model; `_guided_only` withdraws `plan` once it has been answered in the turn.
- Answers: the frontend replaces any UUID the model wrote (`(File: <id>)`, backticked or bare) with a chip for the matching source (file, entity or chunk id), and drops ids that aren't sources. Don't rely on the prompt alone to keep ids out of answers.
