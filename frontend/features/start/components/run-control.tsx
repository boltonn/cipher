"use client";

import { useRunPlanActions } from "@/features/runs/hooks/use-run-plans";
import type { RunPlan } from "@/features/runs/types";
import { useStartView } from "@/features/start/store";
import { analyticsHref, datasetState, type DatasetStatus } from "@/features/start/utils";
import { cn } from "@/lib/utils";
import { Check, Database, Loader2, Pause, Play, RotateCw, type LucideIcon } from "lucide-react";
import { useRouter } from "next/navigation";

const RADIUS = 18.5;
const AROUND = 2 * Math.PI * RADIUS;

/** The ring around the button: how many of the analytics are done, turning while that can't be told. */
function Ring({ share, isTurning, isDashed }: { share: number; isTurning: boolean; isDashed: boolean }) {
  return (
    <svg
      viewBox="0 0 40 40"
      aria-hidden
      className={cn("absolute inset-0 size-full -rotate-90 fill-none stroke-current", isTurning && "animate-spin")}
    >
      <circle cx="20" cy="20" r={RADIUS} strokeOpacity="0.25" strokeDasharray={isDashed ? "3 3.05" : undefined} />
      {share > 0 && (
        <circle
          cx="20"
          cy="20"
          r={RADIUS}
          strokeWidth="2"
          strokeLinecap="round"
          strokeDasharray={`${share * AROUND} ${AROUND}`}
          className="transition-[stroke-dasharray] duration-700"
        />
      )}
    </svg>
  );
}

const LABELS: Record<DatasetStatus, string> = {
  notStarted: "Choose analytics",
  waiting: "Pause",
  staging: "Pause",
  running: "Pause",
  pausing: "Pausing…",
  paused: "Resume",
  failed: "Try again",
  complete: "Complete",
};

const ICONS: Record<DatasetStatus, LucideIcon> = {
  notStarted: Play,
  waiting: Pause,
  staging: Pause,
  running: Pause,
  pausing: Loader2,
  paused: Play,
  failed: RotateCw,
  complete: Check,
};

const SIZES = {
  sm: { button: "size-9", icon: "size-3.5" },
  md: { button: "size-11", icon: "size-4" },
  lg: { button: "size-14", icon: "size-5" },
};

/** A dataset's round button, like a player's: start, pause, resume or try again. Once complete, only a mark. */
export function RunControl({
  datasetId,
  plans,
  size = "md",
}: {
  datasetId: string;
  plans: RunPlan[] | undefined;
  size?: keyof typeof SIZES;
}) {
  const router = useRouter();
  const setAddingTo = useStartView((state) => state.setAddingTo);
  const { cancelPlan, requeuePlan } = useRunPlanActions();
  const { status, active, resumable, done, total } = datasetState(plans);
  const { button, icon } = SIZES[size];
  const look = cn("relative flex shrink-0 items-center justify-center rounded-full", button);

  if (!plans?.length) {
    return (
      <span className={cn(look, "bg-primary/10 text-primary")}>
        <Database className={icon} />
      </span>
    );
  }

  const isBusy = status === "pausing" || cancelPlan.isPending || requeuePlan.isPending;
  const Icon = isBusy ? Loader2 : ICONS[status];
  const isFilled = Icon === Play || Icon === Pause;
  const inside = (
    <>
      <Ring
        share={status === "complete" ? 1 : status === "staging" ? 0.25 : total ? done / total : 0}
        isTurning={status === "staging"}
        isDashed={status === "notStarted"}
      />
      <Icon
        className={cn(
          "relative",
          icon,
          isFilled && "fill-current",
          Icon === Play && "ml-0.5",
          isBusy && "animate-spin"
        )}
      />
    </>
  );
  if (status === "complete") {
    return (
      <span role="img" aria-label={LABELS.complete} className={cn(look, "text-primary")}>
        {inside}
      </span>
    );
  }

  const press = () => {
    if (active.length) active.forEach(({ planId }) => cancelPlan.mutate(planId));
    else if (resumable.length) resumable.forEach(({ planId }) => requeuePlan.mutate(planId));
    else {
      setAddingTo(datasetId);
      router.push(analyticsHref(datasetId));
    }
  };
  return (
    <button
      type="button"
      aria-label={LABELS[status]}
      title={LABELS[status]}
      disabled={isBusy}
      onClick={press}
      className={cn(
        look,
        "z-10 transition-all outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none",
        status === "failed"
          ? "bg-destructive/10 text-destructive hover:bg-destructive hover:text-background"
          : "bg-primary/10 text-primary hover:bg-primary hover:text-primary-foreground hover:shadow-[0_0_16px_0_var(--primary)]"
      )}
    >
      {inside}
    </button>
  );
}
