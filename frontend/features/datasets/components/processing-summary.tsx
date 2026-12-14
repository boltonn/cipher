"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useEnrichmentProgress } from "@/features/datasets/api";
import { deriveState, metaFor, STATE_TEXT, type StepState } from "@/features/datasets/enrichment-steps";
import { cn, formatCompactNumber } from "@/lib/utils";
import { ArrowRight, Cpu } from "lucide-react";
import Link from "next/link";

const FILL: Record<StepState, string> = {
  done: "bg-primary",
  running: "bg-primary animate-pulse",
  waiting: "bg-muted-foreground/60",
  failed: "bg-destructive/80",
  not_run: "bg-transparent",
};

/** The dataset page's at-a-glance processing status: one segment per step that has run, linking to the full page. */
export function ProcessingSummary({ datasetId }: { datasetId: string }) {
  const { data: progress, isPending } = useEnrichmentProgress(datasetId);
  const href = `/datasets/${datasetId}/processing`;
  const steps = (progress ?? []).map((step) => ({ step, state: deriveState(step) }));
  const count = (state: StepState) => steps.filter((s) => s.state === state).length;
  const failedItems = steps.reduce((sum, { step }) => sum + (step.counts.failed ?? 0), 0);
  const running = count("running");
  const headline =
    steps.length === 0
      ? "Nothing has run yet"
      : running > 0
        ? `${running} running`
        : count("done") === steps.length
          ? "Up to date"
          : "Idle";
  const details = [
    steps.length > 0 && `${count("done")} of ${steps.length} steps done`,
    count("waiting") > 0 && `${count("waiting")} stopped with work waiting`,
    failedItems > 0 && `${formatCompactNumber(failedItems)} failed items`,
  ].filter(Boolean);

  return (
    <section className="mt-4 rounded-2xl border border-border bg-muted/40 p-5 backdrop-blur-2xl">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2">
          <Cpu size={14} className="shrink-0 text-primary" />
          <h2 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Processing</h2>
          {isPending ? (
            <Skeleton className="h-3.5 w-40" />
          ) : (
            <p className="truncate text-xs text-muted-foreground">
              <span className={cn("font-medium", running > 0 ? "text-primary" : "text-foreground")}>{headline}</span>
              {details.length > 0 && ` · ${details.join(" · ")}`}
            </p>
          )}
        </div>
        <Link
          href={href}
          className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-primary hover:underline"
        >
          {steps.length === 0 && !isPending ? "Choose what to run" : "Open processing"} <ArrowRight size={12} />
        </Link>
      </div>
      {steps.length > 0 && (
        <Link href={href} aria-label="Open processing" className="mt-3 flex gap-1">
          {steps.map(({ step, state }) => {
            const pct = state === "done" || state === "failed" ? 100 : Math.round(step.progress * 100);
            return (
              <Tooltip key={step.enrichmentType}>
                <TooltipTrigger asChild>
                  <span className="flex h-3 flex-1 items-center">
                    <span className="h-1.5 w-full overflow-hidden rounded-full bg-border">
                      <span className={cn("block h-full", FILL[state])} style={{ width: `${pct}%` }} />
                    </span>
                  </span>
                </TooltipTrigger>
                <TooltipContent className="text-xs">
                  <span className="font-medium">{metaFor(step.enrichmentType).label}</span> · {STATE_TEXT[state]}
                  {state !== "done" && state !== "failed" && ` · ${pct}%`}
                  {(step.counts.failed ?? 0) > 0 && ` · ${formatCompactNumber(step.counts.failed ?? 0)} failed`}
                </TooltipContent>
              </Tooltip>
            );
          })}
        </Link>
      )}
    </section>
  );
}
