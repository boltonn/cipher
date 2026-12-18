"use client";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { featureChipClass } from "@/features/entities/components/resolution-feature-chip";
import { RESOLUTION_FEATURE_META } from "@/features/entities/lib/resolution-features";
import { cn } from "@/lib/utils";
import { BookOpen } from "lucide-react";

/** Every resolution signal chip with its plain-language definition. */
export function SignalGlossaryList({ className }: { className?: string }) {
  return (
    <dl className={cn("divide-y divide-border/60", className)}>
      {Object.values(RESOLUTION_FEATURE_META).map((m) => (
        <div key={m.label} className="flex flex-col gap-1 p-3 sm:flex-row sm:gap-4">
          <dt className="sm:w-40 sm:shrink-0">
            <span className={featureChipClass()}>{m.label}</span>
            {m.veto && <span className="ml-1 text-[11px] uppercase tracking-wide text-destructive">can veto</span>}
          </dt>
          <dd className="text-xs leading-relaxed text-muted-foreground">{m.blurb}</dd>
        </div>
      ))}
    </dl>
  );
}

/** "Signal glossary" link that opens the chip definitions in place. */
export function SignalGlossaryButton() {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <BookOpen size={12} className="text-annotation" />
          Signal glossary
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-[70vh] w-[36rem] max-w-[calc(100vw-2rem)] overflow-y-auto p-0">
        <div className="border-b border-border/60 px-3 py-2 text-xs text-muted-foreground">
          What each <span className={featureChipClass()}>amber</span> chip on a suggested match means.{" "}
          <span className={featureChipClass(true)}>Red</span> is a conflict that rules the match out.
        </div>
        <SignalGlossaryList />
      </PopoverContent>
    </Popover>
  );
}
