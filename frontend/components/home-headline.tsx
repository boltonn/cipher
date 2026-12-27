"use client";

import { cn } from "@/lib/utils";
import { useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";

const DECODE_LINE = "documents · emails · images -> typed & searchable";
const DECODE_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#$%&*+=<>/\\|~^";

/**
 * A short, one-time decode: the line resolves left-to-right from noise into
 * the real string, unresolved characters shown in the app's existing
 * AI/ML-annotation color. Literalizes what Cipher does (unknown -> typed)
 * with the same color the rest of the app already uses for "model output,
 * not yet confirmed" -- not a decorative effect.
 */
const DECODE_TOTAL_FRAMES = 18;

function scrambleFrame(text: string, revealed: number) {
  return text
    .split("")
    .map((ch, i) => {
      if (ch === " " || i < revealed) return ch;
      return DECODE_GLYPHS[Math.floor(Math.random() * DECODE_GLYPHS.length)];
    })
    .join("");
}

function DecodeLine({ text }: { text: string }) {
  const prefersReducedMotion = useReducedMotion();
  const [display, setDisplay] = useState(text);
  const [done, setDone] = useState(false);
  const settled = Boolean(prefersReducedMotion) || done;

  useEffect(() => {
    if (prefersReducedMotion) return;
    let frame = 0;
    const id = setInterval(() => {
      frame += 1;
      setDisplay(scrambleFrame(text, Math.floor((frame / DECODE_TOTAL_FRAMES) * text.length)));
      if (frame >= DECODE_TOTAL_FRAMES) {
        clearInterval(id);
        setDone(true);
      }
    }, 40);
    return () => clearInterval(id);
  }, [text, prefersReducedMotion]);

  return (
    <p
      className={cn(
        "font-mono text-xs tracking-tight transition-colors duration-300",
        settled ? "text-muted-foreground" : "text-annotation"
      )}
    >
      {settled ? text : display}
    </p>
  );
}

/** What Cipher is for, at the top of Home. */
export function HomeHeadline({ className }: { className?: string }) {
  return (
    <>
      <DecodeLine text={DECODE_LINE} />
      <h1
        className={cn(
          "mt-3 max-w-xl text-4xl font-bold tracking-tight text-foreground sm:text-5xl",
          "animate-in fade-in-0 slide-in-from-bottom-2 duration-700 motion-reduce:animate-none",
          className
        )}
      >
        Turn unknown data into something you can search.
      </h1>
    </>
  );
}
