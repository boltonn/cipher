"use client";

/**
 * @author: @kokonutui
 * @description: AI Tool Calls
 * @version: 1.1.0
 * @date: 2026-10-31
 * @license: MIT
 * Vendored from the kokonutui registry (ai-tool-calls).
 * @website: https://kokonutui.com
 * @github: https://github.com/kokonut-labs/kokonutui
 */

import { CalendarCheck, ChevronDown, ChevronRight, FileText, Search, Wrench } from "lucide-react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { createElement, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/**
 * The states an AI SDK tool part goes through, so `part.state` can be passed
 * straight in. `output-available`, `output-error` and `output-denied` end
 * a call; the rest show it running.
 */
export type ToolCallState =
  | "input-streaming"
  | "input-available"
  | "approval-requested"
  | "approval-responded"
  | "output-available"
  | "output-error"
  | "output-denied";

export interface ToolCallItem {
  /** Stable across renders, e.g. the part's `toolCallId`. */
  id: string;
  /** The tool's name, such as `web_search`. Picks the icon. */
  tool: string;
  /** While it runs, e.g. "Searching the web". Defaults to the tool's name. */
  running?: string;
  /** Once done, e.g. "Searched the web". Defaults to `running`. */
  done?: string;
  /** The main argument: a query, a URL, a file. */
  detail?: string;
  /** A short result, e.g. "8 results". */
  result?: string;
  /**
   * Where the call is. Give every call a state to drive the list from your
   * stream; leave them all out and the calls play through on `duration`.
   */
  state?: ToolCallState;
  /** Shown in place of the result when the call fails. */
  error?: string;
  /** Demo only: how long the call takes, in ms. */
  duration?: number;
  /** CIPHER: what the call found, shown when the row is opened. */
  preview?: ReactNode;
  icon?: ReactNode;
}

export interface AIToolCallsProps {
  /** The user's message, drawn as a bubble. Only the demo draws one by default. */
  prompt?: string;
  /** The calls in this reply, oldest first. Demo calls when omitted. */
  calls?: ToolCallItem[];
  /** The reply under the calls, shown once every call has ended. */
  answer?: ReactNode;
  className?: string;
}

const EASE_OUT = [0.23, 1, 0.32, 1] as const;
const FOLD_DELAY = 650;
const DEMO_DURATION = 1000;
const SEARCH_TOOL = /search/;
const READ_TOOL = /read|fetch|page|file/;
const BOOK_TOOL = /calendar|availab|book/;
const SEPARATORS = /[_-]+/g;

const DEMO_PROMPT = "Find me a quiet hotel in Alfama for Nov 14–16, under €200";

const DEMO_CALLS: ToolCallItem[] = [
  {
    id: "search",
    tool: "web_search",
    running: "Searching the web",
    done: "Searched the web",
    detail: "quiet hotels Alfama Lisbon",
    result: "8 results",
    duration: 1300,
  },
  {
    id: "read",
    tool: "read_page",
    running: "Reading",
    done: "Read",
    detail: "memmo-alfama.com/rooms",
    result: "1 page",
    duration: 900,
  },
  {
    id: "rooms",
    tool: "check_availability",
    running: "Checking rooms",
    done: "Checked rooms",
    detail: "Memmo Alfama · Nov 14–16",
    result: "€184 / night",
    duration: 1200,
  },
];

const DEMO_ANSWER =
  "Memmo Alfama has a terrace room free for Nov 14–16 at €184 a night. It sits on a pedestrian lane above the river, so it stays quiet after dark, and breakfast is included.";

const iconFor = (tool: string) => {
  if (SEARCH_TOOL.test(tool)) {
    return Search;
  }
  if (READ_TOOL.test(tool)) {
    return FileText;
  }
  if (BOOK_TOOL.test(tool)) {
    return CalendarCheck;
  }
  return Wrench;
};

/** A tint per kind of tool, so the folded stack reads at a glance. */
const tintFor = (tool: string) => {
  if (SEARCH_TOOL.test(tool)) return "bg-primary/10 text-primary ring-primary/20";
  if (READ_TOOL.test(tool)) return "bg-glow-from/15 text-glow-from ring-glow-from/25";
  if (BOOK_TOOL.test(tool)) return "bg-glow-to/10 text-glow-to ring-glow-to/25";
  return "bg-card text-muted-foreground ring-border";
};

/** The same tints as text only, for the icons in the open list. */
const inkFor = (tool: string) => {
  if (SEARCH_TOOL.test(tool)) return "text-primary";
  if (READ_TOOL.test(tool)) return "text-chart-4 dark:text-chart-1";
  if (BOOK_TOOL.test(tool)) return "text-chart-3 dark:text-chart-2";
  return "text-muted-foreground";
};

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)}s`;

const ended = (state?: ToolCallState) =>
  state === "output-available" || state === "output-error" || state === "output-denied";

const failed = (state?: ToolCallState) => state === "output-error" || state === "output-denied";

const runningLabel = (call: ToolCallItem) => call.running ?? call.tool.replace(SEPARATORS, " ");

/**
 * Plays calls one after another on their `duration`, as the states a stream
 * would give them. Only runs while `active`.
 */
function usePlayback(calls: ToolCallItem[], active: boolean) {
  const [current, setCurrent] = useState(0);

  useEffect(() => {
    if (!active || current >= calls.length) {
      return;
    }
    const next = setTimeout(() => setCurrent((i) => i + 1), calls[current].duration ?? DEMO_DURATION);
    return () => clearTimeout(next);
  }, [active, current, calls]);

  return calls.slice(0, Math.min(current + 1, calls.length)).map<ToolCallItem>((call, i) => ({
    ...call,
    state: i < current ? "output-available" : "input-available",
  }));
}

/**
 * When each call started and ended, as this component saw it. Calls that
 * were already over when it mounted (an older message) have no times, so
 * their reply shows no duration rather than a wrong one.
 */
function useTimings(calls: ToolCallItem[]) {
  // Times are stamped from timers (never during render): within ~100ms, which the display rounds to anyway.
  const [times, setTimes] = useState<Record<string, { start?: number; end?: number }> | null>(null);
  const [now, setNow] = useState(0);
  const latest = useRef(calls);
  const anyRunning = calls.some((call) => !ended(call.state));
  const signature = calls.map((call) => `${call.id}:${ended(call.state) ? 1 : 0}`).join(",");

  useEffect(() => {
    latest.current = calls;
  });

  useEffect(() => {
    const stamp = () => {
      const at = performance.now();
      setNow(at);
      setTimes((previous) => {
        const next = { ...previous };
        for (const call of latest.current) {
          const entry = next[call.id];
          if (!entry) {
            next[call.id] = previous === null && ended(call.state) ? {} : { start: at };
          } else if (ended(call.state) && entry.start !== undefined && entry.end === undefined) {
            next[call.id] = { ...entry, end: at };
          }
        }
        return next;
      });
    };
    const first = setTimeout(stamp, 0);
    const tick = anyRunning ? setInterval(stamp, 100) : undefined;
    return () => {
      clearTimeout(first);
      if (tick) clearInterval(tick);
    };
  }, [signature, anyRunning]);

  const elapsed = (id: string) => {
    const entry = times?.[id];
    if (entry?.start === undefined) {
      return;
    }
    return (entry.end ?? Math.max(now, entry.start)) - entry.start;
  };

  return { elapsed };
}

/** A value, or the demo's when the component runs as the demo. */
function withDemo<T>(value: T | undefined, isDemo: boolean, demo: T) {
  return value ?? (isDemo ? demo : undefined);
}

/** The calls as they stand: from props when they carry states, else played. */
function useCalls(source: ToolCallItem[]) {
  const playing = source.every((call) => call.state === undefined);
  const played = usePlayback(source, playing);
  return playing ? played : source;
}

/** What the header and the screen reader line say about the calls. */
function summarize(calls: ToolCallItem[], elapsed: (id: string) => number | undefined) {
  const finished = calls.length > 0 && calls.every((call) => ended(call.state));
  const failures = calls.filter((call) => failed(call.state)).length;
  const durations = calls.map((call) => elapsed(call.id));
  const timed = calls.length > 0 && durations.every((d) => d !== undefined);
  const noun = calls.length === 1 ? "tool" : "tools";
  const failedNote = failures > 0 ? `, ${failures} failed` : "";
  return {
    finished,
    summary: `Used ${calls.length} ${noun}${failedNote}`,
    total: timed ? durations.reduce<number>((sum, d) => sum + (d ?? 0), 0) : undefined,
    active: calls.find((call) => !ended(call.state)),
  };
}

/**
 * Folds the list away a beat after the last call ends, then shows the
 * answer. A reply that was already done when it mounted starts folded.
 */
function useFold(finished: boolean, key: number) {
  const [doneAtMount] = useState(finished);
  const [userOpen, setUserOpen] = useState<boolean | null>(null);
  // The calls (by count) the list last folded after; new calls reopen it until they end.
  const [foldedFor, setFoldedFor] = useState<number | null>(doneAtMount ? key : null);
  const answered = finished && foldedFor === key;

  useEffect(() => {
    if (!finished || foldedFor === key) {
      return;
    }
    const fold = setTimeout(() => {
      setFoldedFor(key);
      setUserOpen(null);
    }, FOLD_DELAY);
    return () => clearTimeout(fold);
  }, [finished, foldedFor, key]);

  const open = userOpen ?? !answered;
  const setOpen = (update: (open: boolean) => boolean) => setUserOpen(update(open));
  return { doneAtMount, open, setOpen, answered };
}

export default function AIToolCalls({ prompt, calls: callsProp, answer, className }: AIToolCallsProps) {
  const listId = useId();
  const isDemo = callsProp === undefined;
  const calls = useCalls(callsProp ?? DEMO_CALLS);
  const { elapsed } = useTimings(calls);
  const { finished, summary, total, active } = summarize(calls, elapsed);
  const { doneAtMount, open, setOpen, answered } = useFold(finished, calls.length);
  // The demo brings its own question and answer; a real reply only shows
  // what it's given, since the app draws the conversation around it.
  const shownPrompt = withDemo(prompt, isDemo, DEMO_PROMPT);
  const shownAnswer = withDemo(answer, isDemo, DEMO_ANSWER);

  return (
    <MotionConfig reducedMotion="user">
      <div className={cn("flex w-full max-w-md flex-col gap-4", className)} data-state={finished ? "done" : "running"}>
        {shownPrompt ? (
          <p className="max-w-[85%] self-end text-pretty rounded-2xl rounded-br-md bg-muted px-3.5 py-2 text-[14px] text-foreground leading-snug">
            {shownPrompt}
          </p>
        ) : null}

        <div>
          <button
            aria-controls={listId}
            aria-expanded={open}
            className="group flex h-7 items-center gap-2 rounded-md text-[13px] outline-hidden focus-visible:ring-2 focus-visible:ring-ring/50"
            disabled={!finished}
            onClick={() => setOpen((o) => !o)}
            type="button"
          >
            <AnimatePresence initial={false} mode="popLayout">
              {finished ? (
                <motion.span
                  animate={{ opacity: 1 }}
                  className="flex items-center"
                  initial={{ opacity: 0 }}
                  key="stack"
                  transition={{ duration: 0.2 }}
                >
                  <IconStack calls={calls} still={doneAtMount} />
                </motion.span>
              ) : (
                <motion.span className="flex size-5 items-center justify-center" exit={{ opacity: 0 }} key="spin">
                  <Spinner />
                </motion.span>
              )}
            </AnimatePresence>
            <AnimatePresence initial={false} mode="popLayout">
              <motion.span
                animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                className={cn(
                  "font-medium transition-colors duration-150",
                  finished
                    ? "text-muted-foreground group-hover:text-foreground dark:group-hover:text-foreground"
                    : "text-foreground"
                )}
                exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
                initial={{ opacity: 0, y: 4, filter: "blur(2px)" }}
                key={finished ? "used" : "working"}
                transition={{ duration: 0.2, ease: EASE_OUT }}
              >
                {finished ? summary : "Working"}
              </motion.span>
            </AnimatePresence>
            {total === undefined ? null : (
              <span className="font-mono text-[11.5px] text-muted-foreground tabular-nums">{seconds(total)}</span>
            )}
            {finished && (
              <ChevronRight
                aria-hidden="true"
                className={cn(
                  "size-3.5 text-muted-foreground transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
                  open && "rotate-90"
                )}
              />
            )}
          </button>

          <AnimatePresence initial={false}>
            {open && calls.length > 0 && (
              <motion.div
                animate={{ height: "auto", opacity: 1 }}
                className="overflow-hidden"
                exit={{ height: 0, opacity: 0 }}
                id={listId}
                initial={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.3, ease: EASE_OUT }}
              >
                <ol className="ml-[9.5px] border-border border-l pt-1 pl-[18px]">
                  <AnimatePresence initial={false}>
                    {calls.map((call) => (
                      <CallRow call={call} elapsed={elapsed(call.id)} key={call.id} />
                    ))}
                  </AnimatePresence>
                </ol>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <AnimatePresence>
          {answered && shownAnswer ? (
            <motion.div
              animate={{ opacity: 1, filter: "blur(0px)", y: 0 }}
              className="text-pretty text-[15px] text-foreground leading-7"
              initial={doneAtMount ? false : { opacity: 0, filter: "blur(4px)", y: 4 }}
              transition={{ duration: 0.4, ease: EASE_OUT, delay: 0.1 }}
            >
              {shownAnswer}
            </motion.div>
          ) : null}
        </AnimatePresence>
        <p aria-live="polite" className="sr-only">
          {finished ? summary : active && runningLabel(active)}
        </p>
      </div>
    </MotionConfig>
  );
}

function IconStack({ calls, still }: { calls: ToolCallItem[]; still: boolean }) {
  return calls.map((call, i) => {
    const icon = iconFor(call.tool);
    return (
      <motion.span
        animate={{ x: 0, opacity: 1 }}
        className={cn(
          "-ml-1.5 flex size-5 items-center justify-center rounded-full ring-1 first:ml-0",
          failed(call.state) ? "bg-destructive/10 text-destructive ring-destructive/30" : tintFor(call.tool)
        )}
        initial={still ? false : { x: -6 * i, opacity: 0 }}
        key={call.id}
        style={{ zIndex: calls.length - i }}
        transition={{ duration: 0.3, ease: EASE_OUT }}
      >
        {call.icon ?? createElement(icon, { className: "size-2.5" })}
      </motion.span>
    );
  });
}

function CallRow({ call, elapsed }: { call: ToolCallItem; elapsed?: number }) {
  // CIPHER: a row with a preview opens to show what the call found.
  const [open, setOpen] = useState(false);
  const icon = iconFor(call.tool);
  const running = !ended(call.state);
  const error = failed(call.state);
  let trailing: ReactNode = call.result;
  if (running) {
    trailing = elapsed === undefined ? null : seconds(elapsed);
  } else if (error) {
    trailing = call.error ?? (call.state === "output-denied" ? "Denied" : "Failed");
  }
  return (
    <motion.li
      animate={{ height: "auto", opacity: 1, filter: "blur(0px)" }}
      className="list-none"
      data-state={running ? "running" : call.state}
      initial={{ height: 0, opacity: 0, filter: "blur(3px)" }}
      transition={{ duration: 0.3, ease: EASE_OUT }}
    >
      <div
        aria-expanded={call.preview ? open : undefined}
        className={cn(
          "flex h-8 items-center gap-2 text-[13px]",
          call.preview && "-mx-1.5 cursor-pointer rounded-md px-1.5 hover:bg-muted/60"
        )}
        onClick={call.preview ? () => setOpen((o) => !o) : undefined}
        onKeyDown={
          call.preview
            ? (event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setOpen((o) => !o);
                }
              }
            : undefined
        }
        role={call.preview ? "button" : undefined}
        tabIndex={call.preview ? 0 : undefined}
      >
        {createElement(icon, {
          "aria-hidden": true,
          className: cn("size-3.5 shrink-0", error ? "text-destructive" : inkFor(call.tool)),
        })}
        <span className={cn("shrink-0", running ? "text-foreground" : "text-muted-foreground")}>
          {running ? runningLabel(call) : (call.done ?? runningLabel(call))}
        </span>
        {call.detail ? (
          <span className="min-w-0 truncate font-mono text-[11.5px] text-muted-foreground">{call.detail}</span>
        ) : null}
        <span className="ml-auto shrink-0 pl-2 text-[12px] tabular-nums">
          <AnimatePresence initial={false} mode="popLayout">
            <motion.span
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              className={cn(
                "block",
                running && "font-mono text-[11.5px] text-muted-foreground",
                !running && error && "text-destructive",
                !(running || error) && "text-muted-foreground"
              )}
              exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
              initial={{ opacity: 0, y: 4, filter: "blur(2px)" }}
              key={running ? "time" : "result"}
              transition={{ duration: 0.18, ease: EASE_OUT }}
            >
              {trailing}
            </motion.span>
          </AnimatePresence>
        </span>
        {call.preview ? (
          <ChevronDown
            aria-hidden="true"
            className={cn("size-3 shrink-0 opacity-50 transition-transform duration-200", open && "rotate-180")}
          />
        ) : null}
      </div>
      <AnimatePresence initial={false}>
        {open && call.preview ? (
          <motion.div
            animate={{ height: "auto", opacity: 1, filter: "blur(0px)" }}
            className="overflow-hidden"
            exit={{ height: 0, opacity: 0, filter: "blur(3px)" }}
            initial={{ height: 0, opacity: 0, filter: "blur(3px)" }}
            transition={{ duration: 0.25, ease: EASE_OUT }}
          >
            <div className="mb-1.5 ml-5.5 border-l border-border pl-3">{call.preview}</div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </motion.li>
  );
}

function Spinner() {
  return (
    <motion.svg
      animate={{ rotate: 360 }}
      aria-hidden="true"
      className="size-3.5 text-foreground"
      fill="none"
      transition={{
        duration: 0.6,
        ease: "linear",
        repeat: Number.POSITIVE_INFINITY,
      }}
      viewBox="0 0 16 16"
    >
      <circle cx="8" cy="8" opacity="0.15" r="6.25" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 1.75a6.25 6.25 0 0 1 6.25 6.25" stroke="currentColor" strokeLinecap="round" strokeWidth="1.5" />
    </motion.svg>
  );
}
