"use client";

import type { RunPlan } from "@/features/runs/types";
import { useTimeLeft } from "@/features/start/hooks/use-time-left";
import { useStartView } from "@/features/start/store";
import {
  analyticCount,
  analyticsHref,
  datasetState,
  finishTime,
  stepLabel,
  timeText,
  type DatasetStatus,
} from "@/features/start/utils";
import { cn } from "@/lib/utils";
import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";

/** How each status of a dataset reads, wherever datasets are listed. */
export const STATUS_LABEL: Record<DatasetStatus, string> = {
  notStarted: "Ready for analytics",
  waiting: "Waiting to start",
  staging: "Staging files",
  running: "Processing",
  pausing: "Pausing…",
  paused: "Paused",
  complete: "Complete",
  failed: "Needs attention",
};

/** A dataset's status in words, with the analytic it was paused at or the ones that failed. */
export function StatusText({ plans, className }: { plans: RunPlan[]; className?: string }) {
  if (!plans.length) return null;
  const { status, isLive, failed, steps } = datasetState(plans);
  const pausedAt = steps.find((step) => step.status !== "completed" && step.dateStarted);
  return (
    <span
      className={cn(
        "block truncate text-xs",
        failed.length ? "text-destructive" : isLive ? "text-primary" : "text-muted-foreground",
        className
      )}
    >
      {failed.length
        ? `${failed.map((step) => stepLabel(step.stepType)).join(", ")} failed`
        : status === "paused" && pausedAt
          ? `Paused at ${stepLabel(pausedAt.stepType)}`
          : STATUS_LABEL[status]}
    </span>
  );
}

/** How many of its analytics are done. Once it has stopped, a link to run more. */
export function AnalyticsCount({
  datasetId,
  plans,
  withNoun = false,
}: {
  datasetId: string;
  plans: RunPlan[];
  /** `14 analytics` where no label says what is counted. */
  withNoun?: boolean;
}) {
  const router = useRouter();
  const setAddingTo = useStartView((state) => state.setAddingTo);
  const { isRunning, done, total } = datasetState(plans);
  if (!total) return "None yet";
  const count = withNoun ? analyticCount(done, total) : done === total ? String(total) : `${done} of ${total}`;
  if (isRunning) return withNoun ? `${count} done` : count;
  return (
    <button
      type="button"
      title="Run more analytics"
      className="relative z-10 inline-flex items-center gap-1 text-primary hover:underline"
      onClick={() => {
        setAddingTo(datasetId);
        router.push(analyticsHref(datasetId));
      }}
    >
      {count} <Plus size={12} />
    </button>
  );
}

/** The time its analytics still take, `15 to 43 min left`, and below it when that is over, once it has started. */
export function TimeLeft({
  datasetId,
  plans,
  isLarge = false,
}: {
  datasetId: string;
  plans: RunPlan[];
  isLarge?: boolean;
}) {
  const { toRun, isLive } = datasetState(plans);
  const left = useTimeLeft({ datasetId, steps: toRun });
  if (!left) return null;
  const isKnown = left.high >= 1;
  const isAlmostDone = !isKnown && !left.uncounted.length && !left.untimed.length;
  return (
    <>
      <span
        className={cn(
          "block font-semibold text-foreground tabular-nums",
          isLarge ? "text-2xl leading-8 tracking-tight" : "text-sm"
        )}
      >
        {isKnown
          ? `${timeText(left.low, left.high)}${isLive ? " left" : ""}`
          : isAlmostDone
            ? "Almost done"
            : "Time not known yet"}
      </span>
      {isKnown && isLive && (
        <span className="block text-xs text-muted-foreground tabular-nums">
          Done by about {finishTime(left.dateGenerated, left.high)}
        </span>
      )}
    </>
  );
}
