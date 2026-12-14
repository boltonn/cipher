"use client";

/**
 * @author: @kokonutui
 * @description: AI Plan
 * @version: 1.0.0
 * @date: 2026-12-07
 * @license: MIT
 * Vendored from the kokonutui registry (ai-plan).
 * @website: https://kokonutui.com
 * @github: https://github.com/kokonut-labs/kokonutui
 */

import { ChevronRight, X } from "lucide-react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** `skipped`: the agent moved on without running it (added for CIPHER). */
export type PlanStepStatus = "pending" | "running" | "done" | "error" | "skipped";

export interface PlanStep {
  /** Stable across renders. */
  id: string;
  title: string;
  /** What the step is doing right now, shown under it while it runs. */
  detail?: string;
  status: PlanStepStatus;
}

export interface AIPlanProps {
  /** What the plan is for, e.g. "Launch the spring sale". */
  title?: string;
  /** The steps, in order. A demo plays when omitted. */
  steps?: PlanStep[];
  /**
   * True while the agent is still writing the plan. The steps arrive as
   * text, and the progress rail waits until it is done.
   */
  drafting?: boolean;
  className?: string;
}

const EASE_OUT = [0.23, 1, 0.32, 1] as const;
const ROW = 40;
const WORDS = /(\s+)/;

const DEMO_TITLE = "Launch the spring sale email";

const DEMO_STEPS: { title: string; detail: string }[] = [
  {
    title: "Pull last spring's results",
    detail: "Reading 1,284 orders from March",
  },
  {
    title: "Pick who gets it",
    detail: "Customers who bought twice, 3,410 people",
  },
  {
    title: "Draft the email",
    detail: "Subject line, three products, one code",
  },
  { title: "Schedule it", detail: "Tuesday 9:00 in each customer's time zone" },
  {
    title: "Report after a day",
    detail: "Opens, clicks and orders against last year",
  },
];

const TYPE_MS = 420;
const STEP_MS = 1700;

/**
 * The demo: the plan is written step by step, then worked through, then
 * starts over after a pause.
 */
function useDemo(active: boolean) {
  const [tick, setTick] = useState(0);
  const typing = DEMO_STEPS.length * 4;
  const working = DEMO_STEPS.length;

  useEffect(() => {
    if (!active) {
      return;
    }
    const drafting = tick < typing;
    const delay = drafting ? TYPE_MS / 4 : STEP_MS;
    const next = setTimeout(
      () => setTick((t) => (t >= typing + working + 3 ? 0 : t + 1)),
      tick === typing ? 700 : delay
    );
    return () => clearTimeout(next);
  }, [active, tick, typing, working]);

  if (tick < typing) {
    const written = Math.floor(tick / 4);
    const part = (tick % 4) / 4;
    const steps: PlanStep[] = DEMO_STEPS.slice(0, written + 1).map((step, i) => {
      const words = step.title.split(WORDS);
      return {
        id: `s${i}`,
        title: i < written ? step.title : words.slice(0, Math.max(1, Math.ceil(words.length * part))).join(""),
        status: "pending",
      };
    });
    return { steps, drafting: true };
  }
  const current = tick - typing;
  const steps: PlanStep[] = DEMO_STEPS.map((step, i) => {
    let status: PlanStepStatus = "pending";
    if (i < current) {
      status = "done";
    } else if (i === current) {
      status = "running";
    }
    return { id: `s${i}`, title: step.title, detail: step.detail, status };
  });
  return { steps, drafting: false };
}

export default function AIPlan({ title, steps: stepsProp, drafting: draftingProp = false, className }: AIPlanProps) {
  const listId = useId();
  const isDemo = stepsProp === undefined;
  const demo = useDemo(isDemo);
  const steps = stepsProp ?? demo.steps;
  const drafting = isDemo ? demo.drafting : draftingProp;
  const shownTitle = title ?? (isDemo ? DEMO_TITLE : undefined);

  const done = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const skipped = steps.filter((s) => s.status === "skipped").length;
  const failed = steps.some((s) => s.status === "error");
  const finished = !drafting && steps.length > 0 && done === steps.length;
  const current = steps.findIndex((s) => s.status === "running");
  // How far down the rail is filled: to the running step, or past the last
  // finished one.
  const reach = current >= 0 ? current : done - 1;

  const [userOpen, setUserOpen] = useState<boolean | null>(null);
  const [folded, setFolded] = useState(false);
  useEffect(() => {
    if (!finished) {
      return;
    }
    const fold = setTimeout(() => setFolded(true), 1200);
    return () => clearTimeout(fold);
  }, [finished]);
  const open = !finished || (userOpen ?? !folded);

  let state = "running";
  if (drafting) {
    state = "drafting";
  } else if (finished) {
    state = "done";
  }

  let status = `Step ${Math.min(done + 1, steps.length)} of ${steps.length}`;
  if (drafting) {
    status = "Writing the plan";
  } else if (finished) {
    status = skipped
      ? `Done · ${steps.length - skipped} of ${steps.length} run`
      : `Done · ${steps.length} ${steps.length === 1 ? "step" : "steps"}`;
  } else if (failed) {
    status = "Stopped";
  }

  return (
    <MotionConfig reducedMotion="user">
      <div
        className={cn("w-full max-w-md rounded-[22px] bg-foreground/[0.035] p-1 ring-1 ring-border", className)}
        data-state={state}
      >
        <div className="rounded-[18px] bg-card shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.18)] ring-1 ring-border dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_12px_32px_-16px_rgb(0_0_0/0.7)]">
          <button
            aria-controls={listId}
            aria-expanded={open}
            className="flex w-full items-end gap-3 rounded-[18px] px-4 pt-3.5 pb-3 text-left outline-hidden focus-visible:ring-2 focus-visible:ring-primary/40"
            disabled={!finished}
            onClick={() => setUserOpen(!open)}
            type="button"
          >
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
                <svg aria-hidden="true" className="size-3 text-primary" fill="none" viewBox="0 0 12 12">
                  <circle cx="2.5" cy="2.5" fill="currentColor" r="1.5" />
                  <circle cx="9.5" cy="9.5" r="1.5" stroke="currentColor" strokeWidth="1.2" />
                  <path
                    d="M4 2.5h3.5a2 2 0 0 1 0 4h-3a2 2 0 0 0 0 4H8"
                    stroke="currentColor"
                    strokeDasharray="1.6 1.4"
                    strokeLinecap="round"
                    strokeWidth="1.2"
                  />
                </svg>
                Plan
              </span>
              <span className="block truncate font-medium text-[14px] text-foreground">{shownTitle}</span>
            </span>
            <span className="flex h-5 shrink-0 items-center gap-2">
              <AnimatePresence initial={false} mode="popLayout">
                <motion.span
                  animate={{
                    opacity: 1,
                    transform: "translateY(0px)",
                    filter: "blur(0px)",
                  }}
                  className={cn("text-[12px] tabular-nums", failed ? "text-destructive" : "text-muted-foreground")}
                  exit={{
                    opacity: 0,
                    transform: "translateY(-4px)",
                    filter: "blur(2px)",
                  }}
                  initial={{
                    opacity: 0,
                    transform: "translateY(4px)",
                    filter: "blur(2px)",
                  }}
                  key={status}
                  transition={{ duration: 0.2, ease: EASE_OUT }}
                >
                  {drafting ? <Shimmer>{status}</Shimmer> : status}
                </motion.span>
              </AnimatePresence>
              {finished ? (
                <ChevronRight
                  aria-hidden="true"
                  className={cn(
                    "size-3.5 text-muted-foreground transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
                    open && "rotate-90"
                  )}
                />
              ) : null}
            </span>
          </button>

          <Segments drafting={drafting} folded={!open} steps={steps} />

          {/* Grows to fit as steps are written, folds when the plan is done. */}
          <Collapse id={listId} open={open}>
            <ol className="relative px-4 pt-2 pb-2">
              {steps.map((step, i) => (
                <Row
                  filled={!drafting && i < reach}
                  index={i}
                  isLast={i === steps.length - 1}
                  key={step.id}
                  step={step}
                />
              ))}
            </ol>
            <Live drafting={drafting} failed={failed} finished={finished} steps={steps} />
          </Collapse>
        </div>
        <p aria-live="polite" className="sr-only">
          {status}
        </p>
      </div>
    </MotionConfig>
  );
}

/**
 * One segment per step. Together they read as one indigo bar; the
 * running segment carries a light that sweeps across it.
 */
function Segments({ steps, drafting, folded }: { steps: PlanStep[]; drafting: boolean; folded: boolean }) {
  const count = steps.length;
  if (drafting) {
    // One bar while the plan is written, so segments don't resize per step.
    return (
      <div aria-hidden="true" className={cn("px-4 transition-[padding] duration-300", folded ? "pb-4" : "pb-1")}>
        <span className="relative block h-1 overflow-hidden rounded-full bg-muted">
          <Sweep />
        </span>
      </div>
    );
  }
  return (
    <div
      aria-hidden="true"
      className={cn("flex gap-1 px-4 transition-[padding] duration-300", folded ? "pb-4" : "pb-1")}
    >
      {steps.map((step, i) => (
        <motion.span
          animate={{ opacity: 1 }}
          className="relative h-1 flex-1 overflow-hidden rounded-full bg-muted"
          initial={{ opacity: 0 }}
          key={step.id}
          transition={{ duration: 0.2 }}
        >
          <span
            className={cn(
              "absolute inset-0 rounded-full transition-[clip-path] duration-500 ease-[cubic-bezier(0.23,1,0.32,1)]",
              step.status === "error" && "bg-destructive",
              step.status === "done" || step.status === "error"
                ? "[clip-path:inset(0_0_0_0)]"
                : "[clip-path:inset(0_100%_0_0)]"
            )}
            style={{
              backgroundImage:
                step.status === "error" ? undefined : "linear-gradient(90deg, var(--glow-from), var(--glow-to))",
              backgroundSize: `${count * 100}% 100%`,
              backgroundPosition: `${count > 1 ? (i / (count - 1)) * 100 : 0}% 0`,
            }}
          />
          {step.status === "running" && !drafting ? <Sweep /> : null}
        </motion.span>
      ))}
    </div>
  );
}

const HEIGHT_SPRING = { type: "spring", duration: 0.35, bounce: 0 } as const;

/**
 * Animates to its content's measured height, so the card grows smoothly as
 * steps arrive instead of stepping a row at a time. Starts at auto so the
 * first render matches the server.
 */
function Collapse({ open, id, children }: { open: boolean; id: string; children: ReactNode }) {
  const inner = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | "auto">("auto");
  useEffect(() => {
    const el = inner.current;
    if (!el) {
      return;
    }
    const observer = new ResizeObserver(() => setHeight(el.offsetHeight));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <motion.div
      animate={{ height: open ? height : 0, opacity: open ? 1 : 0 }}
      className="overflow-hidden"
      id={id}
      inert={!open}
      initial={false}
      transition={{ height: HEIGHT_SPRING, opacity: { duration: 0.2 } }}
    >
      <div ref={inner}>{children}</div>
    </motion.div>
  );
}

/**
 * One fixed line under the steps that says what is happening now. It swaps
 * its text in place, so the rows above never move.
 */
function Live({
  steps,
  drafting,
  finished,
  failed,
}: {
  steps: PlanStep[];
  drafting: boolean;
  finished: boolean;
  failed: boolean;
}) {
  const at = steps.findIndex((s) => s.status === "running");
  const running = at >= 0 ? steps[at] : undefined;
  let key = "idle";
  let text: ReactNode = null;
  if (drafting) {
    key = `draft-${steps.length}`;
    text = <Shimmer>{`Writing step ${steps.length}`}</Shimmer>;
  } else if (failed) {
    const stopped = steps.findIndex((s) => s.status === "error");
    key = "failed";
    text = <span className="text-destructive">Stopped at step {stopped + 1}</span>;
  } else if (finished) {
    key = "done";
    const notRun = steps.filter((s) => s.status === "skipped").length;
    text = notRun
      ? `${steps.length - notRun} run · ${notRun} not run`
      : steps.length === 1
        ? "Step done"
        : `All ${steps.length} steps done`;
  } else if (running) {
    key = `run-${running.id}`;
    text = (
      <>
        <span className="font-mono text-[11px] text-primary tabular-nums">{at + 1}</span>
        <Shimmer>{running.detail ?? running.title}</Shimmer>
      </>
    );
  }
  return (
    <div className="relative flex h-10 items-center overflow-hidden border-border border-t px-4 text-[12.5px] text-muted-foreground">
      <AnimatePresence initial={false} mode="popLayout">
        <motion.span
          animate={{
            opacity: 1,
            transform: "translateY(0px)",
            filter: "blur(0px)",
          }}
          className="flex min-w-0 items-center gap-2 truncate"
          exit={{
            opacity: 0,
            transform: "translateY(-6px)",
            filter: "blur(2px)",
          }}
          initial={{
            opacity: 0,
            transform: "translateY(6px)",
            filter: "blur(2px)",
          }}
          key={key}
          transition={{ duration: 0.22, ease: EASE_OUT }}
        >
          {text}
        </motion.span>
      </AnimatePresence>
    </div>
  );
}

/** An orange light that runs across the live segment, over and over. */
function Sweep() {
  return (
    <motion.span
      animate={{ transform: "translateX(100%)" }}
      className="absolute inset-y-0 left-0 w-full max-w-48 bg-gradient-to-r from-transparent via-glow-to to-transparent dark:via-glow-from"
      initial={{ transform: "translateX(-100%)" }}
      transition={{
        duration: 1.1,
        ease: [0.65, 0, 0.35, 1],
        repeat: Number.POSITIVE_INFINITY,
        repeatDelay: 0.15,
      }}
    />
  );
}

/** Sweeps a highlight across text while it runs; off for reduced motion. */
function Shimmer({ children, className }: { children: string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    const sweep = el.animate([{ backgroundPosition: "100% 0" }, { backgroundPosition: "0% 0" }], {
      duration: 1800,
      iterations: Number.POSITIVE_INFINITY,
      easing: "linear",
    });
    return () => sweep.cancel();
  }, []);
  return (
    <span
      className={cn(
        "bg-[length:250%_100%] bg-[position:100%_0] bg-clip-text text-transparent [--base:var(--muted-foreground)] [background-image:linear-gradient(90deg,var(--base)_40%,var(--glow-to)_50%,var(--base)_60%)] ",
        className
      )}
      ref={ref}
    >
      {children}
    </span>
  );
}

function Row({
  step,
  index,
  isLast,
  filled,
}: {
  step: PlanStep;
  index: number;
  isLast: boolean;
  /** The rail below this step is filled: the work has moved past it. */
  filled: boolean;
}) {
  const running = step.status === "running";
  return (
    <motion.li
      animate={{ opacity: 1, transform: "translateY(0px)" }}
      className="relative flex list-none items-start gap-3"
      data-state={step.status}
      initial={{ opacity: 0, transform: "translateY(4px)" }}
      style={{ minHeight: ROW }}
      transition={{ duration: 0.25, ease: EASE_OUT }}
    >
      {isLast ? null : (
        <>
          <span
            aria-hidden="true"
            className="absolute top-8 bottom-[-8px] left-[11.5px] w-px bg-[repeating-linear-gradient(to_bottom,var(--border)_0_3px,transparent_3px_6px)] dark:bg-[repeating-linear-gradient(to_bottom,var(--border)_0_3px,transparent_3px_6px)]"
          />
          <span
            aria-hidden="true"
            className={cn(
              "absolute top-8 bottom-[-8px] left-[11.5px] w-px origin-top bg-gradient-to-b from-glow-from to-glow-to transition-transform duration-500 ease-[cubic-bezier(0.77,0,0.175,1)] motion-reduce:transition-none",
              filled ? "scale-y-100" : "scale-y-0"
            )}
          />
        </>
      )}
      <span className="relative z-10 mt-2 flex size-6 shrink-0 items-center justify-center">
        <Node index={index} status={step.status} />
      </span>
      <div className="min-w-0 flex-1 pt-[9px] pb-2">
        <p
          className={cn(
            "text-[13.5px] leading-5 transition-colors duration-300",
            step.status === "pending" && "text-muted-foreground",
            running && "font-medium text-foreground",
            step.status === "done" && "text-foreground/80",
            step.status === "error" && "text-destructive",
            step.status === "skipped" && "text-muted-foreground line-through decoration-muted-foreground/60"
          )}
        >
          {running ? <Shimmer className="[--base:var(--foreground)]">{step.title}</Shimmer> : step.title}
        </p>
      </div>
    </motion.li>
  );
}

/** The number, a ring that runs while the step does, then a drawn check. */
function Node({ status, index }: { status: PlanStepStatus; index: number }) {
  const arcId = useId();
  const shell =
    "absolute inset-0 flex items-center justify-center rounded-full transition-[opacity,background-color,box-shadow] duration-300";
  return (
    <>
      <span
        className={cn(
          shell,
          "bg-card font-medium text-[11px] tabular-nums",
          status === "running"
            ? "text-glow-to shadow-[0_0_0_4px_color-mix(in_oklch,var(--glow-to)_12%,transparent)] ring-1 ring-glow-to/30 dark:shadow-[0_0_0_4px_color-mix(in_oklch,var(--glow-to)_18%,transparent),0_0_16px_color-mix(in_oklch,var(--glow-to)_30%,transparent)]"
            : "text-muted-foreground outline-dashed outline-1 outline-border -outline-offset-1",
          status === "done" || status === "error" ? "opacity-0" : "opacity-100"
        )}
      >
        {index + 1}
      </span>
      {status === "running" ? (
        <motion.svg
          animate={{ rotate: 360 }}
          aria-hidden="true"
          className="absolute inset-0 size-6 text-primary"
          fill="none"
          transition={{
            duration: 0.9,
            ease: "linear",
            repeat: Number.POSITIVE_INFINITY,
          }}
          viewBox="0 0 24 24"
        >
          <defs>
            <linearGradient id={arcId} x1="0" x2="1" y1="0" y2="0">
              <stop offset="0%" style={{ stopColor: "var(--glow-from)", stopOpacity: 0 }} />
              <stop offset="100%" style={{ stopColor: "var(--glow-to)" }} />
            </linearGradient>
          </defs>
          <path
            d="M12 0.75A11.25 11.25 0 0 1 23.25 12"
            stroke={`url(#${arcId})`}
            strokeLinecap="round"
            strokeWidth="1.5"
          />
        </motion.svg>
      ) : null}
      <span
        className={cn(
          shell,
          status === "error"
            ? "bg-destructive text-primary-foreground"
            : "bg-gradient-to-b from-glow-from to-glow-to text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.3),0_1px_3px_color-mix(in_oklch,var(--glow-to)_35%,transparent)]",
          status === "done" || status === "error" ? "opacity-100" : "opacity-0"
        )}
      >
        {status === "error" ? (
          <X className="size-3" strokeWidth={3} />
        ) : (
          <svg aria-hidden="true" className="size-3" fill="none" viewBox="0 0 12 12">
            <motion.path
              animate={{ pathLength: status === "done" ? 1 : 0 }}
              d="M2.5 6.2 5 8.6l4.5-5"
              initial={false}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth="2"
              transition={{ duration: 0.3, ease: EASE_OUT, delay: 0.1 }}
            />
          </svg>
        )}
      </span>
    </>
  );
}
