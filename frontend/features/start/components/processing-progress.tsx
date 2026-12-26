"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { useEnrichmentEstimates, useEnrichmentProgress } from "@/features/datasets/api";
import { sumEstimates } from "@/features/datasets/request-types";
import { RUN_STATUS_ICON } from "@/features/runs/components/run-status-icon";
import { useRunPlanActions } from "@/features/runs/hooks/use-run-plans";
import type { RunPlan } from "@/features/runs/types";
import { LIVE } from "@/features/runs/utils";
import { blockedSteps, errorLine, latestSteps, stepLabel, timeLeft } from "@/features/start/utils";
import { cn } from "@/lib/utils";
import { ArrowRight, RotateCw, Square } from "lucide-react";
import Link from "next/link";

/** The list of analytics it replaces is long, so the page may be scrolled far down. Stable, so it runs once. */
const showTop = (element: HTMLElement | null) => element?.scrollIntoView({ block: "start" });

/** The queued analytics: how far each is, time left, and where to go when it's over. */
export function ProcessingProgress({ datasetId, plan }: { datasetId: string; plan: RunPlan }) {
  const steps = latestSteps(plan);
  const blocked = blockedSteps(steps);
  const isOver = !steps.some(
    (step) => LIVE.includes(step.status) || (step.status === "queued" && !blocked.has(step.stepType))
  );
  const { data: progress } = useEnrichmentProgress(datasetId, { isLive: !isOver });
  const { data: estimates } = useEnrichmentEstimates(datasetId, { isLive: !isOver });
  const { cancelPlan, requeueRun } = useRunPlanActions();
  const progressByType = new Map(progress?.map((entry) => [entry.enrichmentType, entry]));
  const done = steps.filter((step) => step.status === "completed").length;
  const left = timeLeft(steps, estimates?.items ?? []);

  return (
    <section ref={showTop} className="scroll-mt-36 rounded-2xl border border-border bg-muted/40">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border px-5 py-4">
        <div>
          <h2 className="text-sm font-medium text-foreground">
            {!isOver ? "Processing" : done === steps.length ? "Done" : "Finished, but not everything ran"}
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {done} of {steps.length} steps done
            {!isOver && left.length > 0 && <span className="text-annotation"> · {sumEstimates(left)} left</span>}
          </p>
        </div>
        {isOver ? (
          <Button asChild>
            <Link href={`/datasets/${datasetId}`}>
              See the results <ArrowRight />
            </Link>
          </Button>
        ) : (
          <ConfirmDialog
            trigger={
              <Button variant="outline" size="sm">
                <Square size={12} /> Stop
              </Button>
            }
            title="Stop processing?"
            description="What is already done is kept. You can run the rest later from the dataset's processing page."
            confirmLabel="Stop"
            onConfirm={() => cancelPlan.mutate(plan.planId)}
            isPending={cancelPlan.isPending}
          />
        )}
      </div>
      <ul className="divide-y divide-border/60">
        {steps.map((step) => {
          const entry = progressByType.get(step.stepType);
          const isBlocked = blocked.has(step.stepType);
          const handled = entry ? entry.total - (entry.counts.pending ?? 0) - (entry.counts.processing ?? 0) : 0;
          const percent = entry?.total ? Math.round((handled / entry.total) * 100) : 0;
          return (
            <li key={step.stepType} className="px-5 py-3">
              <div className="flex items-center gap-3">
                {RUN_STATUS_ICON[isBlocked ? "cancelled" : step.status]}
                <span
                  className={cn(
                    "text-sm",
                    step.status === "queued" || isBlocked ? "text-muted-foreground" : "text-foreground"
                  )}
                >
                  {stepLabel(step.stepType)}
                </span>
                <span
                  className={cn(
                    "ml-auto text-xs tabular-nums",
                    step.status === "failed" ? "text-destructive" : "text-muted-foreground"
                  )}
                >
                  {isBlocked
                    ? "Not run: an earlier step didn't finish"
                    : step.status === "running"
                      ? entry?.total
                        ? `${percent}%`
                        : "Starting"
                      : step.status === "queued"
                        ? "Waiting"
                        : step.status === "cancelling"
                          ? "Stopping"
                          : step.status === "completed"
                            ? ""
                            : step.status === "failed"
                              ? "Failed"
                              : "Stopped"}
                </span>
                {step.status === "failed" && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => requeueRun.mutate(step.id)}
                    disabled={requeueRun.isPending}
                  >
                    <RotateCw size={12} /> Try again
                  </Button>
                )}
              </div>
              {step.status === "running" && !!entry?.total && (
                <div className="mt-2 ml-6 h-1 overflow-hidden rounded-full bg-border">
                  <div className="h-full bg-primary transition-all" style={{ width: `${percent}%` }} />
                </div>
              )}
              {step.status === "failed" && step.errorMessage && (
                <p className="mt-1 ml-6 line-clamp-2 text-xs text-muted-foreground">{errorLine(step.errorMessage)}</p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
