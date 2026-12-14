"use client";

/**
 * @author: @kokonutui
 * @description: AI Stack Trace
 * @version: 1.0.0
 * @date: 2026-12-07
 * @license: MIT
 * @website: https://kokonutui.com
 * @github: https://github.com/kokonut-labs/kokonutui
 */

import { ChevronRight, RotateCcw, Sparkles, X } from "lucide-react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";

export interface StackFrame {
  /** The function, e.g. `getTotal`. */
  fn: string;
  /** The file, as the stack names it. */
  file: string;
  line: number;
  column?: number;
  /**
   * The code around the line, to open under the frame. `start` is the line
   * number of the first entry.
   */
  source?: { start: number; lines: string[] };
  /** A dependency or runtime frame. Defaults to paths in node_modules or node:. */
  library?: boolean;
}

export interface AIStackTraceProps {
  /** The tool that failed, e.g. `read_order`. */
  tool?: string;
  /** The error's name and message. A demo error shows when omitted. */
  error?: { name: string; message: string };
  /** The frames, innermost first. Use `parseStack` for an `Error.stack`. */
  frames?: StackFrame[];
  /** How long the call ran before it failed, in ms. */
  duration?: number;
  /** Shows Retry, and calls it when pressed. */
  onRetry?: () => void;
  /** Shows Fix, and calls it when pressed. */
  onFix?: () => void;
  /** CIPHER: the header when no tool failed, e.g. "The assistant stopped". */
  title?: string;
  /** CIPHER: shows a close button in the header. */
  onDismiss?: () => void;
  className?: string;
}

const APPLE = /Mac|iPhone|iPad/;
const WORD = /^[\w$]+/;
/** One period of a wave, repeated under the word that threw (CIPHER: a mask over the theme's red). */
const WAVE = `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='6' height='4'%3E%3Cpath d='M0 3 1.5 1 3 3 4.5 1 6 3' fill='none' stroke='black' stroke-width='1.1'/%3E%3C/svg%3E")`;
const EASE_OUT = [0.23, 1, 0.32, 1] as const;
const LIBRARY = /node_modules|^node:|\(node:|^internal\//;
// CIPHER: Python packages (site-packages) name their group too.
const PACKAGE = /(?:node_modules|site-packages)\/((?:@[^/]+\/)?[^/]+)/;
const FRAME = /^\s*at (?:(.+?) \()?(.+?):(\d+)(?::(\d+))?\)?$/;

/** Turns an `Error.stack` string into frames. Lines that are not frames are skipped. */
export function parseStack(stack: string): StackFrame[] {
  return stack.split("\n").flatMap((line) => {
    const match = FRAME.exec(line);
    if (!match) {
      return [];
    }
    const [, fn, file, row, col] = match;
    return [
      {
        fn: fn ?? "<anonymous>",
        file,
        line: Number(row),
        column: col ? Number(col) : undefined,
      },
    ];
  });
}

const DEMO_ERROR = {
  name: "TypeError",
  message: "Cannot read properties of undefined (reading 'items')",
};

const DEMO_FRAMES: StackFrame[] = [
  {
    fn: "getTotal",
    file: "lib/orders.ts",
    line: 42,
    column: 15,
    source: {
      start: 39,
      lines: [
        "export function getTotal(order: Order) {",
        "  const cart = order.cart;",
        "  // Older orders were saved before carts existed.",
        "  return cart.items.reduce(",
        "    (sum, item) => sum + item.price * item.qty,",
        "    0",
      ],
    },
  },
  {
    fn: "readOrder",
    file: "app/api/orders/[id]/route.ts",
    line: 18,
    column: 44,
    source: {
      start: 16,
      lines: [
        "  const order = await db.order.findUnique({ where: { id } });",
        "  if (!order) return notFound();",
        "  return Response.json({ ...order, total: getTotal(order) });",
        "}",
      ],
    },
  },
  {
    fn: "AppRouteRouteModule.do",
    file: "node_modules/next/dist/server/route-modules/app-route/module.js",
    line: 312,
    column: 21,
  },
  {
    fn: "AppRouteRouteModule.handle",
    file: "node_modules/next/dist/server/route-modules/app-route/module.js",
    line: 449,
    column: 18,
  },
  {
    fn: "doRender",
    file: "node_modules/next/dist/server/base-server.js",
    line: 1468,
    column: 34,
  },
  {
    fn: "process.processTicksAndRejections",
    file: "node:internal/process/task_queues",
    line: 95,
    column: 5,
  },
];

const isLibrary = (frame: StackFrame) => frame.library ?? LIBRARY.test(frame.file);

/** Runs of your own frames, with each run of library frames folded into one group. */
function group(frames: StackFrame[]) {
  const groups: { library: boolean; frames: StackFrame[] }[] = [];
  for (const frame of frames) {
    const library = isLibrary(frame);
    const last = groups.at(-1);
    if (last && last.library === library && library) {
      last.frames.push(frame);
    } else {
      groups.push({ library, frames: [frame] });
    }
  }
  return groups;
}

export default function AIStackTrace({
  tool,
  error: errorProp,
  frames: framesProp,
  duration,
  onRetry,
  onFix,
  title,
  onDismiss,
  className,
}: AIStackTraceProps) {
  const isDemo = errorProp === undefined;
  const error = errorProp ?? DEMO_ERROR;
  const frames = framesProp ?? (isDemo ? DEMO_FRAMES : []);
  const shownTool = tool ?? (isDemo ? "read_order" : undefined);
  const shownDuration = duration ?? (isDemo ? 214 : undefined);
  const groups = group(frames);
  const firstOwn = frames.findIndex((f) => !isLibrary(f) && f.source);
  const [open, setOpen] = useState<number | null>(firstOwn >= 0 ? firstOwn : null);
  const [fixing, setFixing] = useState(false);
  const retry = onRetry ?? (isDemo ? () => undefined : undefined);
  const fix = onFix ?? (isDemo ? () => setFixing(true) : undefined);

  const starts = groups.map((_, i) => groups.slice(0, i).reduce((sum, g) => sum + g.frames.length, 0));

  return (
    <MotionConfig reducedMotion="user">
      <div
        className={cn("w-full max-w-lg rounded-[22px] bg-foreground/[0.035] p-1 ring-1 ring-border", className)}
        data-state="error"
      >
        <div className="relative isolate overflow-hidden rounded-[18px] bg-card shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.18)] ring-1 ring-border dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_12px_32px_-16px_rgb(0_0_0/0.7)]">
          {/* A rose wash behind the error, fading down into the frames. */}
          <span
            aria-hidden="true"
            className="absolute inset-x-0 top-0 -z-10 h-24 bg-[radial-gradient(90%_100%_at_0%_0%,color-mix(in_oklch,var(--destructive)_12%,transparent),transparent_70%)] dark:bg-[radial-gradient(90%_100%_at_0%_0%,color-mix(in_oklch,var(--destructive)_16%,transparent),transparent_70%)]"
          />
          <ErrorHeader duration={shownDuration} error={error} onDismiss={onDismiss} title={title} tool={shownTool} />

          {frames.length > 0 ? (
            <ol className="border-border border-t px-1.5 py-1.5">
              {groups.map((g, gi) => {
                const start = starts[gi];
                return g.library ? (
                  <LibraryFrames frames={g.frames} key={`lib-${start}`} />
                ) : (
                  <Fragment key={`own-${start}`}>
                    {g.frames.map((frame, i) => (
                      <OwnFrame
                        frame={frame}
                        key={`${frame.file}:${frame.line}`}
                        onToggle={() => setOpen((o) => (o === start + i ? null : start + i))}
                        open={open === start + i}
                      />
                    ))}
                  </Fragment>
                );
              })}
            </ol>
          ) : null}

          <Actions fixing={fixing} frames={frames.length} onFix={fix} onRetry={retry} />
        </div>
      </div>
    </MotionConfig>
  );
}

function ErrorHeader({
  tool: shownTool,
  error,
  duration: shownDuration,
  title,
  onDismiss,
}: {
  tool?: string;
  error: { name: string; message: string };
  duration?: number;
  title?: string;
  onDismiss?: () => void;
}) {
  return (
    <>
      <div className="flex items-center gap-2.5 px-3.5 pt-3">
        <span className="flex size-4 shrink-0 items-center justify-center rounded-full bg-gradient-to-b from-destructive/70 to-destructive text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.3),0_0_0_3px_color-mix(in_oklch,var(--destructive)_12%,transparent)]">
          <X aria-hidden="true" className="size-2.5" strokeWidth={3} />
        </span>
        <span className="min-w-0 truncate text-[13px] text-foreground/80">
          {shownTool ? (
            <>
              <code className="rounded-md bg-foreground/70 px-1.5 py-px font-mono text-[12px] text-foreground ring-1 ring-border">
                {shownTool}
              </code>{" "}
              failed
            </>
          ) : (
            (title ?? "Tool call failed")
          )}
        </span>
        {shownDuration === undefined ? null : (
          <span className="ml-auto font-mono text-[11px] text-muted-foreground tabular-nums">{shownDuration} ms</span>
        )}
        {onDismiss && (
          <button
            aria-label="Dismiss"
            className="-mr-1.5 ml-auto flex size-6 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground/80 dark:hover:bg-foreground/[0.06] dark:hover:text-foreground/80"
            onClick={onDismiss}
            type="button"
          >
            <X aria-hidden="true" className="size-3.5" />
          </button>
        )}
      </div>
      <p className="px-3.5 pt-2 pb-3 font-mono text-[12.5px] leading-5">
        <span className="font-semibold text-destructive">{error.name}</span>
        <span className="text-muted-foreground">: </span>
        <span className="text-foreground">{error.message}</span>
      </p>
    </>
  );
}

/** True on Apple devices, where shortcuts use ⌘ instead of Ctrl. Starts true
 * so the server render matches, then checks once mounted. */
function useIsMac() {
  // CIPHER: read once on the client via useSyncExternalStore (the server render says Mac).
  return useSyncExternalStore(
    () => () => undefined,
    () => APPLE.test(navigator.userAgent),
    () => true
  );
}

function Kbd({ children }: { children: string }) {
  return (
    <span
      aria-hidden="true"
      className="flex h-[18px] items-center rounded-[5px] bg-foreground/[0.14] px-1 font-sans text-[10.5px] text-white/70 [@media(pointer:coarse)]:hidden"
    >
      {children}
    </span>
  );
}

/** A bar of actions, Raycast style: what's there on the left, actions right. */
function Actions({
  onRetry: retry,
  onFix: fix,
  fixing,
  frames,
}: {
  onRetry?: () => void;
  onFix?: () => void;
  fixing: boolean;
  frames: number;
}) {
  const mac = useIsMac();
  const bar = useRef<HTMLDivElement>(null);
  const fixRef = useRef(fix);
  useEffect(() => {
    fixRef.current = fixing ? undefined : fix;
  });
  // ⌘↵ asks to fix while focus is inside the card.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const card = bar.current?.parentElement;
      if (card?.contains(document.activeElement) && (event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        fixRef.current?.();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  if (!(retry || fix)) {
    return null;
  }
  return (
    <div className="flex h-11 items-center gap-1 border-border border-t pr-1.5 pl-3.5" ref={bar}>
      <span className="mr-auto text-[12px] text-muted-foreground tabular-nums">
        {frames} {frames === 1 ? "frame" : "frames"}
      </span>
      {retry ? (
        <button
          className="flex h-8 items-center gap-1.5 rounded-full px-3 font-medium text-[12.5px] text-foreground/80 outline-hidden transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 dark:hover:bg-foreground/[0.06] dark:hover:text-primary-foreground"
          onClick={retry}
          type="button"
        >
          <RotateCcw aria-hidden="true" className="size-3.5" />
          Retry
        </button>
      ) : null}
      {fix ? (
        <button
          className="flex h-8 items-center gap-1.5 rounded-full bg-primary pr-1.5 pl-3 font-medium text-[12.5px] text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.14),0_1px_2px_rgb(0_0_0/0.16)] outline-hidden transition-colors duration-150 hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-destructive/40 active:bg-primary/80 disabled:opacity-70"
          disabled={fixing}
          onClick={fix}
          type="button"
        >
          <Sparkles aria-hidden="true" className="size-3.5 text-destructive" />
          {fixing ? "Asked to fix" : "Ask to fix"}
          <Kbd>{mac ? "⌘↵" : "Ctrl+↵"}</Kbd>
        </button>
      ) : null}
    </div>
  );
}

const fileName = (file: string) => file.split("/").at(-1) ?? file;
const dirName = (file: string) => file.split("/").slice(0, -1).join("/");

function OwnFrame({ frame, open, onToggle }: { frame: StackFrame; open: boolean; onToggle: () => void }) {
  const canOpen = Boolean(frame.source);
  return (
    <li className="list-none">
      <button
        aria-expanded={canOpen ? open : undefined}
        className="flex h-8 w-full items-center gap-2 rounded-lg px-2 text-left outline-hidden transition-colors duration-150 hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-destructive/40 disabled:hover:bg-transparent dark:hover:bg-foreground/[0.04]"
        disabled={!canOpen}
        onClick={onToggle}
        type="button"
      >
        <ChevronRight
          aria-hidden="true"
          className={cn(
            "size-3 shrink-0 text-muted-foreground transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
            open && "rotate-90",
            !canOpen && "opacity-0"
          )}
        />
        <span className="shrink-0 font-mono text-[12px] text-foreground">{frame.fn}</span>
        <span className="min-w-0 truncate font-mono text-[11.5px] text-muted-foreground">
          {dirName(frame.file) ? `${dirName(frame.file)}/` : ""}
          <span className="text-muted-foreground">{fileName(frame.file)}</span>:{frame.line}
          {frame.column ? `:${frame.column}` : ""}
        </span>
      </button>
      <AnimatePresence initial={false}>
        {open && frame.source ? (
          <motion.div
            animate={{ height: "auto", opacity: 1 }}
            className="overflow-hidden"
            exit={{ height: 0, opacity: 0 }}
            initial={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.25, ease: EASE_OUT }}
          >
            <Source frame={frame} source={frame.source} />
          </motion.div>
        ) : null}
      </AnimatePresence>
    </li>
  );
}

/** The code around the frame, its line marked and a caret under the column. */
function Source({ frame, source }: { frame: StackFrame; source: NonNullable<StackFrame["source"]> }) {
  const width = String(source.start + source.lines.length).length;
  return (
    <pre className="mx-2 mt-0.5 mb-2 overflow-x-auto rounded-xl bg-muted/50 py-2 font-mono text-[11.5px] leading-[19px] ring-1 ring-border">
      {source.lines.map((text, i) => {
        const n = source.start + i;
        const hit = n === frame.line;
        return (
          <Fragment key={n}>
            <div
              className={cn(
                "flex pr-3",
                hit
                  ? "bg-gradient-to-r from-destructive/[0.14] via-destructive/[0.05] to-transparent text-foreground"
                  : "text-muted-foreground"
              )}
            >
              <span
                className={cn(
                  "shrink-0 select-none border-l-2 pr-3 pl-2.5 text-right tabular-nums",
                  hit ? "border-destructive text-destructive" : "border-transparent text-foreground/80"
                )}
                style={{ minWidth: `${width + 2.5}ch` }}
              >
                {n}
              </span>
              <span className="whitespace-pre">
                {hit && frame.column ? <Marked column={frame.column} text={text} /> : text}
              </span>
            </div>
          </Fragment>
        );
      })}
    </pre>
  );
}

/**
 * The line that threw, with a wavy rose underline drawn under the word at
 * the error's column.
 */
function Marked({ text, column }: { text: string; column: number }) {
  const at = Math.max(0, column - 1);
  const word = WORD.exec(text.slice(at))?.[0] || text.charAt(at);
  return (
    <>
      {text.slice(0, at)}
      <span className="relative">
        {word}
        <motion.span
          animate={{ clipPath: "inset(0 0% 0 0)" }}
          aria-hidden="true"
          className="absolute inset-x-0 -bottom-[3px] h-[4px] bg-repeat-x"
          initial={{ clipPath: "inset(0 100% 0 0)" }}
          style={{
            backgroundColor: "var(--destructive)",
            maskImage: WAVE,
            maskSize: "6px 4px",
            maskRepeat: "repeat-x",
          }}
          transition={{ duration: 0.4, ease: EASE_OUT, delay: 0.15 }}
        />
      </span>
      {text.slice(at + word.length)}
    </>
  );
}

function LibraryFrames({ frames }: { frames: StackFrame[] }) {
  const [open, setOpen] = useState(false);
  const owners = [
    ...new Set(
      frames.map((f) => {
        const pkg = PACKAGE.exec(f.file);
        return pkg ? pkg[1] : f.file.startsWith("python") ? "python" : "node";
      })
    ),
  ];
  return (
    <li className="list-none">
      <button
        aria-expanded={open}
        className="flex h-8 w-full items-center gap-2 rounded-lg px-2 text-left text-[12px] text-muted-foreground outline-hidden transition-colors duration-150 hover:bg-muted/60 hover:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/50 dark:hover:bg-muted/60 dark:hover:text-foreground/80"
        onClick={() => setOpen((o) => !o)}
        type="button"
      >
        <ChevronRight
          aria-hidden="true"
          className={cn(
            "size-3 shrink-0 transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
            open && "rotate-90"
          )}
        />
        {/* Folded frames drawn as a short stack of edges. */}
        <span aria-hidden="true" className="flex flex-col gap-[2px]">
          {frames.slice(0, 3).map((f) => (
            <span className="h-[2px] w-3 rounded-full bg-border" key={`${f.file}:${f.line}`} />
          ))}
        </span>
        {frames.length} library {frames.length === 1 ? "frame" : "frames"}
        <span className="truncate text-foreground/80">· {owners.join(", ")}</span>
      </button>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.ol
            animate={{ height: "auto", opacity: 1 }}
            className="overflow-hidden"
            exit={{ height: 0, opacity: 0 }}
            initial={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.25, ease: EASE_OUT }}
          >
            {frames.map((frame) => (
              <li
                className="flex h-7 list-none items-center gap-2 pr-2 pl-7 font-mono text-[11.5px]"
                key={`${frame.file}:${frame.line}`}
              >
                <span className="shrink-0 text-muted-foreground">{frame.fn}</span>
                <span className="min-w-0 truncate text-foreground/80">
                  {frame.file}:{frame.line}
                </span>
              </li>
            ))}
          </motion.ol>
        ) : null}
      </AnimatePresence>
    </li>
  );
}
