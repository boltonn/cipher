# Chat agent: charts, analyst-steered searches, research progress

Partly built: the pydantic-ai upgrade and the tool merge. Agreed 2026-12-11, revised 2026-12-12. Current agent: [../chat-agent.md](../chat-agent.md).

The deployed agent is expected to run Claude; the offline field kit runs Gemma 4 E4B. Everything here must
still work, more plainly, on the small model.

## What the Python backend can already send the browser

pydantic-ai's `VercelAIAdapter` (2.80) speaks AI SDK 6's UI message stream, so most AI SDK UI features
work with a Python backend and need no TypeScript agent:

| AI SDK feature | Python side |
|---|---|
| Text, reasoning, tool input/output parts | built in (used today) |
| Custom typed parts (`data-*`) | a tool returns `ToolReturn(return_value=..., metadata=DataChunk(type="data-chart", data=...))`: the model sees `return_value`, the browser gets the data part |
| Tool approval (`approval-requested`, `addToolApprovalResponse`) | `requires_approval` tools → `tool-approval-request` chunk |
| Asking the user (our `ask_user`) | deferred tool calls (used today); `AskUser` / `RequestInput` built in since 2.68 |
| Message queue while a run is going | `data-enqueued-messages` |
| Context compaction notice | `data-compaction` (`SummarizingCompaction`, `ClearToolResults`, `CompactionThreshold`) |
| Sources / files | `source-url`, `source-document`, `file` chunks from tool metadata |

AI SDK 7 waits until pydantic-ai documents support for its stream; its gains are mostly for TypeScript
servers.

## 1. Charts for reports

The agent can show a chart when numbers over time or across people answer the question better than prose.

- Charts come from the tools that already count: `timeline` (emails or events per day / month / year)
  and `search_graph` (who emails whom, strongest connections). **The backend computes the numbers**; the
  model never types data. The tool returns its usual result to the model and the chart as a `data-chart`
  part.
- The chart renders in the reply with the same look as the rest of the app (tokens, dataviz rules), with a
  caption saying what was counted and the scope (datasets, filters, date range).
- **Copy for a report:** copy as image and download PNG/SVG, caption included, at report resolution.
- Charts are reproducible: the part stores the query, so reopening a conversation recomputes it.

## 2. Analyst in the middle of the search

1. **Editable searches.** Each search the agent ran is shown as its filter chips (query, mode, people,
   dates, folders). The analyst edits and re-runs one; the change goes back to the agent as the next
   message ("search changed to …: N files"), so it continues from the analyst's version.
2. **Proposed searches (Guided).** Before a broad question, the agent lists the 3-5 searches it means to
   run; the analyst ticks, edits or adds, then it runs them. Built on the deferred `ask_user` path.
3. **Store relevance judgments** (query, passage, label, who) — already written up in
   [relevance-judgments.md](relevance-judgments.md); also lets marks carry across conversations.

## 3. Kokonut UI components

MIT, copied in through the shadcn registry. Every one ships demo data and some decorative motion
(shimmer, sweeps, glow, cursor-following magnify) to strip, colours to move onto tokens (amber for AI).
Each gets a working preview in the app before it's adopted.

| Component | Where | Notes |
|---|---|---|
| AI Plan | proposed searches as a checklist, then progress as they run | |
| AI Input Selector / AI Input Search | chat composer: Esc stops, ↑ recalls, attach, "/" for scope; a pill to force a kind of search; sources stacking as they're read | no effort menu, no promo header, no usage dots |
| AI Tool Calls | **Built 2026-12-12** (`features/chat/components/agent-activity.tsx`): tool calls + reasoning between two pieces of the reply fold into one "Used N tools" line, open while working, each step opens to its arguments and result. No timings (the stream carries none). The search summary stays separate | |
| AI Stack Trace | failed tool calls and runs (the backend already streams full tracebacks) | full frames for admins |
| AI Model Selector | model picker with provider marks | no effort slider; logos vendored (offline) |
| AI Terminal | live log of an enrichment run on the dataset page | not chat |
| Scroll Index | ticks at search hits and mentions down long file text | no magnify-near-cursor |
| AI Attachment | analyst drops a file into chat (face / image / document lookups) | needs its own design: uploads stay out of datasets unless added |
| AI Inline Edit | report drafting, later | |
| AI Message Queue, AI Memory | follow-ups queued while the agent works; facts kept for the conversation | |

Keep: our citations (relevance marks, open-in-file); confirm dialogs for irreversible actions (no
hold-to-confirm buttons). Not taken: tool approval (the agent only proposes), redaction.

## Order

1. pydantic-ai upgrade — **done 2026-12-11** (2.35.3 → 2.80.0; fixes GHSA-hhg5-78fg-8wp7 in the Vercel
   adapter). Built-ins adopted 2026-12-13: `RetryOnModelErrors`, `CompactionThreshold` + `NativeCompaction`,
   `ToolFailed` via a tool-execute capability; `fit_context` kept, sized from the model's window (see
   [../chat-agent.md](../chat-agent.md) §4).
2. Tools named by what they search (21 → 12) with choice cards in `ask_user` — **done 2026-12-12**, see
   [../chat-agent.md](../chat-agent.md) §1.
3. Chat UI pass with the Kokonut components above, each previewed first.
4. Charts for reports on `timeline` / `search_graph`.
5. Editable searches, then proposed searches.
6. Outside chat: run logs (Terminal), hit ticks in the file viewer (Scroll Index).
7. Uploading files to chat: its own design.

Ruled out for now: analyst-written playbooks (skills), MCP Apps and A2UI (agent-written UI), AI SDK 7.

## Progress 2026-12-12

- **Proposed searches (built):** `plan(goal, searches)` tool, Guided only, once per turn. It's offered up front and is what a broad search (>50 files) now asks for instead of `ask_user`. The browser card (`features/chat/components/plan-card.tsx`) lets the analyst edit or drop each search or say what to do instead, then ticks each one off as it runs; any search the agent skipped shows as "not run". `explain_plan_answers` turns the browser's bare answer into an instruction to the model. A tool called in the same step as `plan`/`ask_user` doesn't run.
- **Tool Calls and AI Plan (built, real Kokonut components):** `components/kokonutui/ai-tool-calls.tsx` draws the agent's steps; `ai-plan.tsx` ticks off approved searches (a `skipped` status was added for "not run"). All three vendored components are recoloured to CIPHER's tokens (primary and the indigo chart shades; destructive for errors); their layout and motion are unchanged.
- **Composer (built, real Kokonut `ai-prompt`):** `features/chat/components/chat-input.tsx` wraps it; additions marked `CIPHER:` in the vendored file (controlled `model`/`busy`, a `tools` slot for Guided/Auto, datasets, export and clear, attachments on since 2026-12-13, see chat-agent.md §4b). Its model menu replaces the old model popover and covers the Model Selector item: provider marks from `@hugeicons` (ChatGPT, Gemini, laptop for local) and Kokonut's own Claude mark, no effort control. The API key field moved to `api-key-popover.tsx` (hidden for the local model). New dependency: `@base-ui/react` (Kokonut's menus).
- **Stack Trace (built, real Kokonut `ai-stack-trace`):** replaces the red error banner on the chat page. `features/chat/lib/traceback.ts` turns the backend's Python traceback (after `---TRACEBACK---`) into frames, innermost first, with the source line and the caret column; site-packages and runtime frames fold by package. Retry re-runs the question; no "Ask to fix".
- **Inline citations (built, real Kokonut `ai-citations`, vendored in `components/kokonutui/`):** ids the model writes in an answer become numbered chips matching the Sources row, with Kokonut's gliding hover preview; a click opens the file.
- **Terminal (built, real Kokonut `ai-terminal`):** a pipeline step's menu has "Show log" ("Show error" when it failed) whenever the step has a log or an error. It shows the command, host, elapsed time from the run's real start, and the last lines of the log. The worker heartbeat stores the log's tail on the run (`enrichment_run.log_tail`, migration 0090) and keeps it when the step ends, so a log written on another host still shows. Workers started before 0090 need a restart to write it.
- **Scroll Index (built, real Kokonut `scroll-index`):** the text view of the search preview pane has a rail of ticks, one per highlighted hit; click one to jump to that hit, hover to see its text. The rail is hidden when the text doesn't scroll.
- **Charts (built):** `timeline` and `search_graph` take `show_chart`; the tool adds a caption (`title`, `scope` with people, dates and datasets, `kind` time or ranking, `unit`) and the browser draws the bars from the tool's own counts (`features/chat/components/report-chart.tsx`), under the step that made it. Hover shows each value; Table lists them; Copy image (PNG), PNG and SVG export in the light theme whatever the screen shows, title, scope and total included, PNG at 3x. The tool tells the model not to repeat the numbers.
- **Editable searches after an answer: removed (2026-12-13).** The analyst edits searches in the proposed-search card before they run; afterwards they type a follow-up. The form's match labels were not CIPHER terms.
- **Attachments (built 2026-12-13):** chat-only, images, documents and emails; see `docs/chat-agent.md` §4b.
- **Suggestions (built 2026-12-13, real Kokonut `ai-suggestions`):** the starting page's questions are its chips (icons in chart colours); `composer={false}` hides its own input and a hovered chip writes itself into the AI Prompt composer through its exported `Ghost` (`preview` prop). Marked `CIPHER:` in both vendored files.
- **Not built:** inline edit (report drafting).
