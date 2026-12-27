"use client";

import { cn } from "@/lib/utils";
import { Minus, Plus } from "lucide-react";
import { useRef, useState } from "react";

const COMMIT_DELAY_MS = 500;

/**
 * A number with − / + buttons, typing, and Up / Down keys -- the app's replacement for sliders. Clicks and key presses
 * are batched: `onCommit` fires once the user pauses or leaves, and a typed value commits on Enter or on leaving, so a
 * refetching filter isn't hit on every tick. Bounds are enforced, not hinted: a button greys out at its bound, digits past `max`
 * are refused, and a value typed under `min` shows red until it commits as `min`.
 */
export function NumberStepper({
  value,
  onCommit,
  min = 0,
  max = 9999,
  step = 1,
  unit,
  label,
  disabled = false,
  className,
}: {
  value: number;
  onCommit: (value: number) => void;
  min?: number;
  max?: number;
  /** − / + move to the previous / next multiple of `step`; typing still takes any whole number in range. */
  step?: number;
  /** Shown after the number, e.g. "%" or "px". */
  unit?: string;
  label: string;
  disabled?: boolean;
  className?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const shown = draft ?? String(value);
  const current = shown === "" ? value : Number(shown);
  const clamp = (n: number) => Math.min(max, Math.max(min, Math.round(n)));
  const belowMin = draft !== null && draft !== "" && current < min;
  const range = `${min}–${max}${unit ?? ""}`;

  const commit = (raw: string) => {
    if (timer.current) clearTimeout(timer.current);
    setDraft(null);
    const n = raw === "" ? value : clamp(Number(raw));
    if (n !== value) onCommit(n);
  };
  const nudge = (direction: 1 | -1) => {
    const snapped = direction > 0 ? Math.floor(current / step + 1) * step : Math.ceil(current / step - 1) * step;
    const next = clamp(snapped);
    setDraft(String(next));
    if (timer.current) clearTimeout(timer.current);
    // A button that greys out at its bound never reports losing focus, so don't wait there.
    timer.current = setTimeout(() => commit(String(next)), next === min || next === max ? 0 : COMMIT_DELAY_MS);
  };

  const button =
    "flex w-7 items-center justify-center text-muted-foreground hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40";
  return (
    <div
      onBlur={(event) => {
        if (draft !== null && !event.currentTarget.contains(event.relatedTarget)) commit(shown);
      }}
      title={belowMin ? `At least ${min}${unit ?? ""}` : range}
      className={cn(
        "flex h-7 shrink-0 items-stretch overflow-hidden rounded-md border border-border",
        belowMin && "border-destructive",
        disabled && "opacity-50",
        className
      )}
    >
      <button
        type="button"
        aria-label={`Lower ${label}`}
        onClick={() => nudge(-1)}
        disabled={disabled || current <= min}
        className={button}
      >
        <Minus size={12} />
      </button>
      <label className="flex items-center border-x border-border px-1.5 text-xs tabular-nums">
        <input
          role="spinbutton"
          aria-label={label}
          aria-valuemin={min}
          aria-valuemax={max}
          aria-valuenow={value}
          aria-invalid={belowMin}
          inputMode="numeric"
          disabled={disabled}
          value={shown}
          size={Math.max(2, String(max).length)}
          onChange={(e) => {
            const digits = e.target.value.replace(/[^0-9]/g, "");
            if (digits === "" || Number(digits) <= max) setDraft(digits);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit(shown);
            else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
              e.preventDefault();
              nudge(e.key === "ArrowUp" ? 1 : -1);
            }
          }}
          className="bg-transparent text-center outline-none"
        />
        {unit && <span className="text-muted-foreground">{unit}</span>}
      </label>
      <button
        type="button"
        aria-label={`Raise ${label}`}
        onClick={() => nudge(1)}
        disabled={disabled || current >= max}
        className={button}
      >
        <Plus size={12} />
      </button>
    </div>
  );
}
