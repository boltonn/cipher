"use client";

import { ProgressBeam } from "@/components/ui/progress-beam";
import { useEnrichmentProgress } from "@/features/datasets/api";
import type { PlanRun } from "@/features/runs/types";
import { StepIcon } from "@/features/start/components/analytic-row";
import { runningWord, stepLabel, stepProgress } from "@/features/start/utils";
import { cn } from "@/lib/utils";

/** What runs on a dataset now: each analytic by name, how many of its files are done, and its own progress bar. */
export function RunningNow({
  datasetId,
  steps,
  isCompact = false,
  className,
}: {
  datasetId: string;
  steps: PlanRun[];
  /** In two lines: the name, and the bar with its percentage. */
  isCompact?: boolean;
  className?: string;
}) {
  const { data } = useEnrichmentProgress(datasetId, { isLive: true });
  return (
    <ul className={cn("grid gap-x-10 gap-y-4", steps.length > 1 && "@3xl:grid-cols-2", className)}>
      {steps.map((step) => {
        const { share, detail } = stepProgress(
          step,
          data?.find((entry) => entry.enrichmentType === step.stepType)
        );
        const isPausing = step.status === "cancelling";
        const isStarting = step.status === "queued" || (!isPausing && !share);
        const state = isPausing ? "Pausing…" : isStarting ? (detail ?? runningWord(share)) : undefined;
        const percent = !!share && !isStarting && `${Math.floor(share * 100)}%`;
        const bar = (
          <ProgressBeam
            value={isStarting ? undefined : share}
            label={stepLabel(step.stepType)}
            className="h-1 flex-1 rounded-full"
          />
        );
        return (
          <li key={step.id} className="min-w-0">
            <div className="flex items-center gap-2 text-sm font-medium text-foreground">
              <StepIcon stepType={step.stepType} className="text-primary" />
              <span className="min-w-0 flex-1 truncate">{stepLabel(step.stepType)}</span>
              {!isCompact && percent && <span className="tabular-nums">{percent}</span>}
            </div>
            {isCompact ? (
              <div className="mt-1.5 flex items-center gap-2.5 text-xs text-muted-foreground tabular-nums">
                {bar} {state ?? percent}
              </div>
            ) : (
              <>
                <div className="mt-2.5 flex">{bar}</div>
                <p className="mt-2 text-xs text-muted-foreground tabular-nums">{state ?? detail}</p>
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}
