"use client";

import type { ToolPart } from "@/components/ai-elements/tool";
import AIPlan, { type PlanStepStatus } from "@/components/kokonutui/ai-plan";
import { Button } from "@/components/ui/button";
import { XIcon } from "lucide-react";
import { useState } from "react";
import { toolNameOf } from "./agent-activity";

/** One `search_text` search the agent means to run (backend `PlannedSearch`). */
export interface PlannedSearch {
  query: string;
  names?: string[] | null;
  filetypeGroup?: string | null;
  dateFrom?: string | null;
  dateTo?: string | null;
  why?: string | null;
}

interface PlanInput {
  goal?: string;
  searches?: (PlannedSearch | string)[];
}

/** What goes back to the agent: the searches to run, or what to do instead. */
export interface PlanAnswer {
  searches: PlannedSearch[];
  instead?: string | null;
}

type StepStatus = PlanStepStatus;

const ENDED = new Set(["output-available", "output-error", "output-denied"]);

/** The model writes snake_case args; a bare string is just the words. */
function asSearch(search: PlannedSearch | string | Record<string, unknown>): PlannedSearch {
  if (typeof search === "string") return { query: search };
  const raw = search as Record<string, unknown>;
  const names = raw.names;
  return {
    query: String(raw.query ?? ""),
    names: Array.isArray(names) ? names.map(String) : typeof names === "string" ? [names] : null,
    filetypeGroup: (raw.filetypeGroup ?? raw.filetype_group ?? null) as string | null,
    dateFrom: (raw.dateFrom ?? raw.date_from ?? null) as string | null,
    dateTo: (raw.dateTo ?? raw.date_to ?? null) as string | null,
    why: (raw.why ?? null) as string | null,
  };
}

function filtersOf(search: PlannedSearch): string[] {
  const dates = search.dateFrom || search.dateTo ? `${search.dateFrom ?? "…"} → ${search.dateTo ?? "…"}` : null;
  return [search.filetypeGroup ? `${search.filetypeGroup}s` : null, ...(search.names ?? []), dates].filter(
    (value): value is string => !!value
  );
}

const normalized = (text: unknown) =>
  String(text ?? "")
    .replace(/["“”']|\b(AND|OR|NOT)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();

/** Each approved search's status, from the `search_text` calls the agent made after the plan. */
function statuses(searches: PlannedSearch[], later: ToolPart[], live: boolean): StepStatus[] {
  const runs = later.filter((part) => toolNameOf(part) === "search_text");
  const used = new Set<number>();
  return searches.map((search) => {
    const at = runs.findIndex(
      (part, i) => !used.has(i) && normalized((part.input as { query?: unknown })?.query) === normalized(search.query)
    );
    if (at < 0) return live ? "pending" : "skipped";
    used.add(at);
    const state = runs[at].state;
    if (!ENDED.has(state)) return "running";
    return state === "output-available" ? "done" : "error";
  });
}

interface PlanCardProps {
  part: ToolPart;
  /** The tool calls after this one in the same reply, to tick off the searches as they run. */
  later: ToolPart[];
  /** The agent is still working on this reply. */
  live: boolean;
  onAnswer: (answer: PlanAnswer) => void;
}

function detailOf(search: PlannedSearch): string | undefined {
  return [...filtersOf(search), search.why].filter(Boolean).join(" · ") || undefined;
}

/**
 * The searches the agent proposes before running them. Until the analyst answers, each one can be
 * edited or dropped (in AI Plan's card); afterwards Kokonut's AI Plan ticks them off as the agent
 * runs them, striking through any it didn't run.
 */
export function PlanCard({ part, later, live, onAnswer }: PlanCardProps) {
  const input = (part.input ?? {}) as PlanInput;
  const proposed = (input.searches ?? []).map(asSearch);
  const answer = part.state === "output-available" ? (part.output as PlanAnswer) : null;

  if (part.state === "input-streaming") {
    return (
      <AIPlan
        title={input.goal}
        drafting
        steps={proposed.map((search, i) => ({ id: String(i), title: search.query, status: "pending" }))}
        className="max-w-none"
      />
    );
  }
  if (!answer) return <PlanEditor goal={input.goal} proposed={proposed} onAnswer={onAnswer} />;
  if (answer.instead) {
    return (
      <PlanShell goal={input.goal} status="Not run">
        <p className="px-4 pb-4 text-[13.5px] text-zinc-500 dark:text-zinc-400">
          You asked instead: <span className="text-zinc-900 dark:text-zinc-100">{answer.instead}</span>
        </p>
      </PlanShell>
    );
  }

  const searches = answer.searches.map(asSearch);
  const steps = statuses(searches, later, live);
  return (
    <AIPlan
      title={input.goal}
      className="max-w-none"
      steps={searches.map((search, i) => ({
        id: String(i),
        title: `“${search.query}”`,
        detail: detailOf(search),
        status: steps[i],
      }))}
    />
  );
}

/** AI Plan's card frame, for the states the component itself doesn't draw (editing, declined). */
function PlanShell({ goal, status, children }: { goal?: string; status: string; children: React.ReactNode }) {
  return (
    <div className="w-full rounded-[22px] bg-zinc-950/[0.035] p-1 ring-1 ring-black/[0.03] dark:bg-white/[0.035] dark:ring-white/[0.04]">
      <div className="rounded-[18px] bg-white shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.18)] ring-1 ring-black/[0.06] dark:bg-zinc-900 dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_12px_32px_-16px_rgb(0_0_0/0.7)] dark:ring-white/[0.08]">
        <div className="flex items-end gap-3 px-4 pt-3.5 pb-3">
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5 text-[11.5px] text-zinc-400 dark:text-zinc-500">
              <span className="size-1.5 rounded-full bg-orange-500 dark:bg-orange-400" />
              Proposed searches
            </span>
            {goal && (
              <span className="block truncate text-[14px] font-medium text-zinc-900 dark:text-zinc-100">{goal}</span>
            )}
          </span>
          <span className="shrink-0 text-[12px] text-zinc-500 tabular-nums dark:text-zinc-400">{status}</span>
        </div>
        {children}
      </div>
    </div>
  );
}

function PlanEditor({
  goal,
  proposed,
  onAnswer,
}: {
  goal?: string;
  proposed: PlannedSearch[];
  onAnswer: (answer: PlanAnswer) => void;
}) {
  const [searches, setSearches] = useState(proposed);
  const [instead, setInstead] = useState("");
  const kept = searches.filter((search) => search.query.trim());
  const edit = (index: number, query: string) =>
    setSearches((current) => current.map((search, i) => (i === index ? { ...search, query } : search)));
  const drop = (index: number) => setSearches((current) => current.filter((_, i) => i !== index));
  const submitInstead = () => instead.trim() && onAnswer({ searches: [], instead: instead.trim() });

  return (
    <PlanShell goal={goal} status="Waiting for you">
      <ol className="px-4 pt-1 pb-2">
        {searches.map((search, i) => (
          <li key={i} className="group flex min-h-10 items-start gap-3">
            <span className="mt-2 flex size-6 shrink-0 items-center justify-center rounded-full text-[11px] font-medium text-zinc-400 tabular-nums outline-1 -outline-offset-1 outline-zinc-300 outline-dashed dark:text-zinc-500 dark:outline-zinc-600">
              {i + 1}
            </span>
            <div className="min-w-0 flex-1 pt-1.5 pb-1">
              <input
                value={search.query}
                onChange={(event) => edit(i, event.target.value)}
                aria-label={`Search ${i + 1} words`}
                className="w-full rounded-md bg-transparent px-1.5 py-1 -ml-1.5 text-[13.5px] leading-5 text-zinc-900 outline-hidden transition-colors hover:bg-zinc-950/[0.04] focus:bg-zinc-950/[0.05] focus:ring-1 focus:ring-orange-500/40 dark:text-zinc-50 dark:hover:bg-white/[0.04] dark:focus:bg-white/[0.06]"
              />
              {detailOf(search) && (
                <p className="truncate text-[12px] text-zinc-500 dark:text-zinc-400">{detailOf(search)}</p>
              )}
            </div>
            <button
              type="button"
              onClick={() => drop(i)}
              aria-label={`Drop search ${i + 1}`}
              className="mt-2 flex size-6 shrink-0 items-center justify-center rounded-full text-zinc-400 opacity-0 transition-opacity group-hover:opacity-100 hover:bg-zinc-950/[0.05] hover:text-zinc-700 focus-visible:opacity-100 dark:hover:bg-white/[0.06] dark:hover:text-zinc-200"
            >
              <XIcon className="size-3.5" />
            </button>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2 border-t border-black/[0.06] px-4 py-2.5 dark:border-white/[0.06]">
        <button
          type="button"
          disabled={kept.length === 0}
          onClick={() => onAnswer({ searches: kept })}
          className="h-8 rounded-full bg-gradient-to-b from-orange-400 to-orange-600 px-3.5 text-[12.5px] font-medium text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.3),0_1px_3px_rgb(234_88_12/0.35)] transition-opacity disabled:opacity-40"
        >
          Run {kept.length === 1 ? "this search" : `these ${kept.length} searches`}
        </button>
        <div className="flex min-w-48 flex-1 items-center gap-1.5">
          <input
            value={instead}
            onChange={(event) => setInstead(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && submitInstead()}
            placeholder="Or say what to do instead…"
            className="h-8 w-full rounded-full bg-zinc-950/[0.04] px-3 text-[12.5px] text-zinc-900 outline-hidden placeholder:text-zinc-400 focus:ring-1 focus:ring-orange-500/40 dark:bg-white/[0.05] dark:text-zinc-100 dark:placeholder:text-zinc-500"
          />
          <Button
            size="sm"
            variant="ghost"
            className="h-8 rounded-full"
            disabled={!instead.trim()}
            onClick={submitInstead}
          >
            Send
          </Button>
        </div>
      </div>
    </PlanShell>
  );
}
