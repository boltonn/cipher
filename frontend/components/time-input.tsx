"use client";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { format, isValid, parse } from "date-fns";
import { Clock } from "lucide-react";
import { useState } from "react";

const TYPED_FORMATS = ["H:mm", "HH:mm", "h:mm a", "h:mma", "h a", "ha", "H"];

/** `HH:mm` from what was typed ("14:30", "2:30 pm", "2pm"), or null when it isn't a time. */
function parseTime(text: string): string | null {
  const trimmed = text.trim().toLowerCase().replace(/\s+/g, " ");
  for (const pattern of TYPED_FORMATS) {
    const parsed = parse(trimmed, pattern, new Date(2000, 0, 1));
    if (isValid(parsed)) return format(parsed, "HH:mm");
  }
  return null;
}

const display = (value: string) => (value ? format(parse(value, "HH:mm", new Date(2000, 0, 1)), "h:mm a") : "");

/**
 * A typed time of day, styled like `DatePicker` (no browser time widget): accepts "14:30", "2:30 pm" or "2pm",
 * commits on blur or Enter, and shows it as "2:30 PM". `value` / `onChange` are `HH:mm`, or "" for no time.
 */
export function TimeInput({
  value,
  onChange,
  placeholder = "Time",
  className,
  compact = false,
  "aria-label": ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  /** Small text, like `DatePicker`'s `compact`. */
  compact?: boolean;
  "aria-label"?: string;
}) {
  const [text, setText] = useState(display(value));
  const [prevValue, setPrevValue] = useState(value);
  if (value !== prevValue) {
    setPrevValue(value);
    setText(display(value));
  }

  const commit = () => {
    if (!text.trim()) return onChange("");
    const parsed = parseTime(text);
    if (parsed) {
      onChange(parsed);
      setText(display(parsed));
    } else {
      setText(display(value));
    }
  };

  return (
    <div className={cn("relative h-9", className)}>
      <Input
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          }
        }}
        placeholder={placeholder}
        aria-label={ariaLabel}
        className={cn("h-full border-border bg-muted/40 pr-9", compact ? "text-xs md:text-xs" : "text-sm")}
      />
      <Clock
        size={14}
        className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground"
      />
    </div>
  );
}
