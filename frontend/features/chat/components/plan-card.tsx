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
  if (part.state === "output-error") return null;
  if (!answer) return <PlanEditor goal={input.goal} proposed={proposed} onAnswer={onAnswer} />;
  if (answer.instead) {
    return (
      <PlanShell goal={input.goal} status="Not run">
        <p className="px-4 pb-4 text-[13.5px] text-muted-foreground">
          You asked instead: <span className="text-foreground">{answer.instead}</span>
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
        title: `“${search.query.replace(/^["“”']+|["“”']+$/g, "")}”`,
        detail: detailOf(search),
        status: steps[i],
      }))}
    />
  );
}

/** AI Plan's card frame, for the states the component itself doesn't draw (editing, declined). */
function PlanShell({ goal, status, children }: { goal?: string; status: string; children: React.ReactNode }) {
  return (
    <div className="w-full rounded-[22px] bg-foreground/[0.035] p-1 ring-1 ring-border">
      <div className="rounded-[18px] bg-card shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.18)] ring-1 ring-border dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_12px_32px_-16px_rgb(0_0_0/0.7)]">
        <div className="flex items-end gap-3 px-4 pt-3.5 pb-3">
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
              <span className="size-1.5 rounded-full bg-primary" />
              Proposed searches
            </span>
            {goal && <span className="block truncate text-[14px] font-medium text-foreground">{goal}</span>}
          </span>
          <span className="shrink-0 text-[12px] text-muted-foreground tabular-nums">{status}</span>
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
            <span className="mt-2 flex size-6 shrink-0 items-center justify-center rounded-full text-[11px] font-medium text-muted-foreground tabular-nums outline-1 -outline-offset-1 outline-border outline-dashed">
              {i + 1}
            </span>
            <div className="min-w-0 flex-1 pt-1.5 pb-1">
              <input
                value={search.query}
                onChange={(event) => edit(i, event.target.value)}
                aria-label={`Search ${i + 1} words`}
                className="w-full rounded-md bg-transparent px-1.5 py-1 -ml-1.5 text-[13.5px] leading-5 text-foreground outline-hidden transition-colors hover:bg-foreground/[0.04] focus:bg-foreground/[0.05] focus:ring-1 focus:ring-primary/40 dark:hover:bg-foreground/[0.04] dark:focus:bg-foreground/[0.06]"
              />
              {detailOf(search) && <p className="truncate text-[12px] text-muted-foreground">{detailOf(search)}</p>}
            </div>
            <button
              type="button"
              onClick={() => drop(i)}
              aria-label={`Drop search ${i + 1}`}
              className="mt-2 flex size-6 shrink-0 items-center justify-center rounded-full text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 hover:bg-foreground/[0.05] hover:text-foreground/80 focus-visible:opacity-100 dark:hover:bg-foreground/[0.06] dark:hover:text-foreground/80"
            >
              <XIcon className="size-3.5" />
            </button>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-2.5">
        <button
          type="button"
          disabled={kept.length === 0}
          onClick={() => onAnswer({ searches: kept })}
          className="h-8 rounded-full bg-gradient-to-b from-glow-from to-glow-to px-3.5 text-[12.5px] font-medium text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.3),0_1px_3px_color-mix(in_oklch,var(--glow-to)_35%,transparent)] transition-opacity disabled:opacity-40"
        >
          Run {kept.length === 1 ? "this search" : `these ${kept.length} searches`}
        </button>
        <div className="flex min-w-48 flex-1 items-center gap-1.5">
          <input
            value={instead}
            onChange={(event) => setInstead(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && submitInstead()}
            placeholder="Or say what to do instead…"
            className="h-8 w-full rounded-full bg-foreground/[0.04] px-3 text-[12.5px] text-foreground outline-hidden placeholder:text-muted-foreground focus:ring-1 focus:ring-primary/40 dark:placeholder:text-muted-foreground"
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
