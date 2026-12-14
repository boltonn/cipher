"use client";

/**
 * @author: @kokonutui
 * @description: AI Suggestions
 * @version: 1.0.0
 * @date: 2026-12-07
 * @license: MIT
 * @website: https://kokonutui.com
 * @github: https://github.com/kokonut-labs/kokonutui
 */

import { ArrowUp, Footprints, Languages, Map as MapIcon, PenLine, RotateCcw } from "lucide-react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";

export interface Suggestion {
  /** The prompt that gets sent. */
  text: string;
  /** A short label for the chip, when the prompt is long. Defaults to `text`. */
  label?: string;
  icon?: ReactNode;
  /** A Tailwind text colour class for the icon, e.g. `text-chart-1`. */
  tint?: string;
}

export interface AISuggestionsProps {
  /** Prompts offered as chips. A demo conversation runs when omitted. */
  suggestions?: Suggestion[];
  /** Called with the prompt when a chip is picked or the composer sends. */
  onSend?: (text: string) => void;
  /** Shown above the chips in an empty chat. */
  greeting?: string;
  placeholder?: string;
  className?: string;
  /** CIPHER: false hides the built-in composer, for a page that has its own (just the greeting and chips). */
  composer?: boolean;
  /** CIPHER: the chip under the pointer or focus, so an outside composer can preview it. */
  onHover?: (suggestion: Suggestion | null) => void;
}

const EASE_OUT = [0.23, 1, 0.32, 1] as const;
const SPRING = { type: "spring", duration: 0.5, bounce: 0.1 } as const;
const WORDS = /(\s+)/;
const DIGIT = /^Digit([1-9])$/;
const APPLE = /Mac|iPhone|iPad/;

const STARTERS: Suggestion[] = [
  {
    text: "Plan a slow Saturday in Seochon",
    icon: <MapIcon />,
    tint: "text-chart-1",
  },
  {
    text: "Find barefoot lifting shoes under ₩150,000",
    label: "Find barefoot lifting shoes",
    icon: <Footprints />,
    tint: "text-chart-2",
  },
  {
    text: "Translate my lease into plain English",
    icon: <Languages />,
    tint: "text-chart-3",
  },
  {
    text: "Draft a reply to my landlord about the deposit",
    label: "Draft a reply to my landlord",
    icon: <PenLine />,
    tint: "text-chart-4",
  },
];

const FOLLOW_UPS: Suggestion[] = [
  { text: "Make it work if it rains" },
  { text: "Add a Korean barbecue dinner" },
  { text: "Keep it under ₩50,000" },
];

const DEMO_REPLY =
  "Start late with coffee on Nuha-ro, walk up Suseong-dong Valley before noon, then spend the afternoon in the bookshops on Jahamun-ro. Everything is within twenty minutes on foot.";

const keyOf = (s: Suggestion) => s.text;

interface Turn {
  id: number;
  prompt: Suggestion;
  /** The chip it came from, so the bubble can grow out of it. */
  from?: string;
}

/** The demo's conversation: one canned reply that streams in, then follow-ups. */
function useDemo() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [reply, setReply] = useState("");
  const [streaming, setStreaming] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) {
        clearTimeout(timer.current);
      }
    },
    []
  );

  const send = (prompt: Suggestion, from?: string) => {
    if (timer.current) {
      clearTimeout(timer.current);
    }
    setTurns([{ id: Date.now(), prompt, from }]);
    setReply("");
    setStreaming(true);
    const words = DEMO_REPLY.split(WORDS);
    let shown = 0;
    const tick = () => {
      shown = Math.min(words.length, shown + 3);
      setReply(words.slice(0, shown).join(""));
      if (shown < words.length) {
        timer.current = setTimeout(tick, 55);
      } else {
        setStreaming(false);
      }
    };
    timer.current = setTimeout(tick, 650);
  };

  const reset = () => {
    if (timer.current) {
      clearTimeout(timer.current);
    }
    setTurns([]);
    setReply("");
    setStreaming(false);
  };

  return { turns, reply, streaming, send, reset };
}

export default function AISuggestions({
  suggestions: suggestionsProp,
  onSend,
  greeting = "What can I help with?",
  placeholder = "Ask anything",
  className,
  composer = true,
  onHover,
}: AISuggestionsProps) {
  const group = useId();
  const isDemo = suggestionsProp === undefined;
  const demo = useDemo();
  const [hovered, setHoveredState] = useState<Suggestion | null>(null);
  const setHovered = (suggestion: Suggestion | null) => {
    setHoveredState(suggestion);
    onHover?.(suggestion);
  };
  const [value, setValue] = useState("");

  const turn = demo.turns.at(-1);
  let suggestions = suggestionsProp ?? STARTERS;
  if (isDemo && turn) {
    suggestions = demo.streaming ? [] : FOLLOW_UPS;
  }

  const send = (prompt: Suggestion, from?: string) => {
    setHovered(null);
    setValue("");
    if (isDemo) {
      demo.send(prompt, from);
    } else {
      onSend?.(prompt.text);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim()) {
      send({ text: value.trim() });
    }
  };

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup id={group}>
        <div
          className={cn("group/sugg flex min-h-[340px] w-full max-w-md flex-col justify-end gap-4", className)}
          data-state={turn ? "chatting" : "empty"}
        >
          {isDemo && turn ? (
            <DemoTurn onReset={demo.reset} reply={demo.reply} streaming={demo.streaming} turn={turn} />
          ) : greeting ? (
            <motion.p
              animate={{ opacity: 1 }}
              className="flex items-center gap-2 font-medium text-[15px] text-foreground"
              initial={{ opacity: 0 }}
              transition={{ duration: 0.3 }}
            >
              <Orb />
              {greeting}
            </motion.p>
          ) : null}

          <Chips
            followUp={Boolean(isDemo && turn)}
            keys={composer}
            onHover={setHovered}
            onPick={send}
            suggestions={suggestions}
          />

          {composer && (
            <form
              className={cn(
                "relative flex h-12 items-center gap-2 rounded-full bg-card pr-2 pl-4 ring-1 ring-border",
                "shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.2)] dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_12px_32px_-16px_rgb(0_0_0/0.7)]",
                "transition-shadow duration-200 has-[input:focus-visible]:shadow-[0_0_0_4px_color-mix(in_oklch,var(--glow-from)_14%,transparent),0_12px_32px_-16px_rgb(0_0_0/0.2)] has-[input:focus-visible]:ring-glow-from/40"
              )}
              onSubmit={submit}
            >
              <span className="relative min-w-0 flex-1">
                <input
                  aria-label="Message"
                  className="w-full bg-transparent text-[16px] text-foreground outline-hidden placeholder:text-muted-foreground sm:text-[14px]"
                  onChange={(e) => setValue(e.target.value)}
                  onKeyDown={(e) => {
                    // ⌥1 to ⌥9 (Alt elsewhere) pick the chip with that number.
                    // e.code, because ⌥ changes the character on a Mac.
                    const digit = DIGIT.exec(e.code);
                    const pick = digit ? suggestions[Number(digit[1]) - 1] : undefined;
                    if (e.altKey && pick) {
                      e.preventDefault();
                      send(pick, keyOf(pick));
                    }
                  }}
                  placeholder={hovered && !value ? "" : placeholder}
                  value={value}
                />
                {/* A chip under the pointer writes itself here as a preview. */}
                <Ghost text={value ? null : (hovered?.text ?? null)} />
              </span>
              <button
                aria-label="Send message"
                className={cn(
                  "flex size-8 shrink-0 items-center justify-center rounded-full outline-hidden",
                  "transition-[background-color,color] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] focus-visible:ring-2 focus-visible:ring-ring/60",
                  value.trim()
                    ? "bg-gradient-to-b from-glow-from to-primary text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.14),0_1px_2px_rgb(0_0_0/0.16)] hover:brightness-110"
                    : "bg-foreground/5 text-foreground/30"
                )}
                disabled={!value.trim()}
                type="submit"
              >
                <ArrowUp className="size-4" strokeWidth={2.25} />
              </button>
            </form>
          )}
        </div>
      </LayoutGroup>
    </MotionConfig>
  );
}

/** CIPHER: exported so another composer can preview a chip the same way; `className` sets its type size. */
export function Ghost({ text, className }: { text: string | null; className?: string }) {
  return (
    <AnimatePresence>
      {text ? (
        <motion.span
          animate={{ clipPath: "inset(0 0% 0 0)", opacity: 1 }}
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute inset-y-0 left-0 flex max-w-full items-center truncate text-[16px] text-muted-foreground sm:text-[14px]",
            className
          )}
          exit={{ opacity: 0, transition: { duration: 0.1 } }}
          initial={{ clipPath: "inset(0 100% 0 0)", opacity: 1 }}
          key={text}
          transition={{ duration: 0.28, ease: EASE_OUT }}
        >
          {text}
        </motion.span>
      ) : null}
    </AnimatePresence>
  );
}

/** True on Apple devices, where the pick key reads ⌥ instead of Alt. Starts
 * true so the server render matches, then checks once mounted. */
function useIsMac() {
  // CIPHER: read once on the client via useSyncExternalStore (the server render says Mac).
  return useSyncExternalStore(
    () => () => undefined,
    () => APPLE.test(navigator.userAgent),
    () => true
  );
}

function Chips({
  suggestions,
  followUp,
  keys,
  onHover,
  onPick,
}: {
  suggestions: Suggestion[];
  followUp: boolean;
  /** CIPHER: the ⌥N hints pick from the built-in composer only. */
  keys: boolean;
  onHover: (s: Suggestion | null) => void;
  onPick: (s: Suggestion, from: string) => void;
}) {
  const mac = useIsMac();
  return (
    <ul aria-label="Suggestions" className="flex min-h-8 flex-wrap gap-2" onPointerLeave={() => onHover(null)}>
      <AnimatePresence mode="popLayout">
        {suggestions.map((suggestion, i) => {
          const key = keyOf(suggestion);
          return (
            <motion.li
              animate={{
                opacity: 1,
                transform: "translateY(0px)",
                filter: "blur(0px)",
              }}
              className="list-none"
              exit={{
                opacity: 0,
                filter: "blur(2px)",
                transition: { duration: 0.15 },
              }}
              initial={{
                opacity: 0,
                transform: "translateY(6px)",
                filter: "blur(2px)",
              }}
              key={key}
              transition={{
                duration: 0.3,
                ease: EASE_OUT,
                delay: (followUp ? 0.15 : 0) + i * 0.05,
              }}
            >
              <motion.button
                className={cn(
                  "flex h-8 items-center gap-1.5 rounded-full bg-card px-3 text-[13px] text-foreground/80 outline-hidden ring-1 ring-border",
                  "shadow-[0_1px_2px_rgb(0_0_0/0.05)] transition-[background-color,color,box-shadow] duration-150 hover:text-foreground hover:ring-glow-from/40 focus-visible:ring-2 focus-visible:ring-primary/50",
                  "dark:bg-white/[0.04] dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.05)] dark:hover:bg-white/[0.07]"
                )}
                layoutId={`chip-${key}`}
                onBlur={() => onHover(null)}
                onClick={() => onPick(suggestion, key)}
                onFocus={() => onHover(suggestion)}
                onPointerEnter={(e) => {
                  if (e.pointerType === "mouse") {
                    onHover(suggestion);
                  }
                }}
                style={{ borderRadius: 999 }}
                transition={SPRING}
                type="button"
              >
                {suggestion.icon ? (
                  <span
                    aria-hidden="true"
                    className={cn(
                      "flex size-3.5 items-center justify-center [&_svg]:size-3.5",
                      suggestion.tint ?? "text-muted-foreground"
                    )}
                  >
                    {suggestion.icon}
                  </span>
                ) : null}
                {suggestion.label ?? suggestion.text}
                {keys && i < 9 ? <Key mac={mac} n={i + 1} /> : null}
              </motion.button>
            </motion.li>
          );
        })}
      </AnimatePresence>
    </ul>
  );
}

/**
 * The chip's number. It slides open while the composer has focus, where
 * pressing it picks the chip.
 */
function Key({ n, mac }: { n: number; mac: boolean }) {
  return (
    <span
      aria-hidden="true"
      className="-mr-1 grid grid-cols-[0fr] transition-[grid-template-columns] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] group-has-[input:focus-visible]/sugg:grid-cols-[1fr] [@media(pointer:coarse)]:hidden"
    >
      <span className="overflow-hidden">
        <span className="ml-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-[5px] bg-muted px-1 text-[11px] text-muted-foreground tabular-nums shadow-[0_0_0_1px_var(--border)]">
          {mac ? `⌥${n}` : `Alt+${n}`}
        </span>
      </span>
    </span>
  );
}

/** A small ring of colour; it turns while a reply is on its way. */
function Orb({ spinning = false }: { spinning?: boolean }) {
  return (
    <span aria-hidden="true" className="relative inline-block size-4 align-middle">
      <motion.span
        animate={spinning ? { rotate: 360 } : { rotate: 0 }}
        className="absolute inset-0 rounded-full bg-[conic-gradient(from_0deg,var(--glow-from),var(--glow-to),var(--primary),var(--glow-from))] [mask:radial-gradient(circle,transparent_52%,#000_56%)]"
        transition={
          spinning
            ? {
                duration: 1.4,
                ease: "linear",
                repeat: Number.POSITIVE_INFINITY,
              }
            : { duration: 0 }
        }
      />
    </span>
  );
}

/** The demo's single turn: the chip grown into a bubble, and the reply. */
function DemoTurn({
  turn,
  reply,
  streaming,
  onReset,
}: {
  turn: Turn;
  reply: string;
  streaming: boolean;
  onReset: () => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <button
          aria-label="Start over"
          className="flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground outline-hidden transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
          onClick={onReset}
          type="button"
        >
          <RotateCcw className="size-3.5" />
        </button>
        <motion.p
          className="max-w-[85%] text-pretty bg-gradient-to-b from-card to-muted px-3.5 py-2 text-[14px] text-foreground leading-snug shadow-[inset_0_1px_0_rgb(255_255_255/0.06),0_1px_2px_rgb(0_0_0/0.04)] ring-1 ring-border"
          initial={turn.from ? false : { opacity: 0 }}
          layoutId={turn.from ? `chip-${turn.from}` : undefined}
          style={{ borderRadius: 20, borderBottomRightRadius: 6 }}
          transition={SPRING}
        >
          {turn.prompt.text}
        </motion.p>
      </div>
      <div className="min-h-[84px] text-pretty text-[15px] text-foreground leading-7">
        {reply || <Orb spinning />}
        {streaming && reply ? (
          <motion.span
            animate={{ opacity: [1, 0.45, 1] }}
            aria-hidden="true"
            className="ml-1 inline-block size-2 translate-y-[-1px] rounded-full bg-gradient-to-br from-glow-from to-glow-to align-middle shadow-[0_0_8px_color-mix(in_oklch,var(--glow-to)_60%,transparent)]"
            transition={{
              duration: 1,
              ease: "easeInOut",
              repeat: Number.POSITIVE_INFINITY,
            }}
          />
        ) : null}
      </div>
    </div>
  );
}
