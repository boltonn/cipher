"use client";

import { useEnrichmentConfig, useEnrichmentProgress } from "@/features/datasets/api";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntityBreakdown } from "@/features/entities/hooks/use-entities";
import { entityTypePlural } from "@/features/entities/lib/entity-type-tree";
import type { EntityType } from "@/features/entities/types";
import { RUN_STATUS_ICON } from "@/features/runs/components/run-status-icon";
import type { PlanRun, RunPlan, RunStatus } from "@/features/runs/types";
import { LIVE } from "@/features/runs/utils";
import { AnalyticInfo } from "@/features/start/components/analytic-info";
import { AnalyticList, AnalyticRow, stepDescription } from "@/features/start/components/analytic-row";
import { CARD, SectionLabel } from "@/features/start/components/start-page";
import {
  blockedSteps,
  datasetState,
  errorLine,
  latestSteps,
  runningWord,
  stepProgress,
  STAGING_STEPS,
  timeText,
} from "@/features/start/utils";
import { cn } from "@/lib/utils";
import Link from "next/link";
import { useState } from "react";

/** How many people, organizations and so on have been found up to now, each opening its own list. */
function FoundSoFar({ datasetId, isLive }: { datasetId: string; isLive: boolean }) {
  const { data } = useEntityBreakdown([datasetId], { isLive });
  if (!data?.byEntityType.length) return null;
  return (
    <section aria-label="Found" className={cn(CARD, "flex flex-wrap items-center gap-x-10 gap-y-4 px-6 py-5")}>
      <SectionLabel>{isLive ? "Found so far" : "Found"}</SectionLabel>
      {data.byEntityType.map(({ key, count }) => {
        const { Icon, textClass } = ENTITY_TYPE_META[key as EntityType];
        return (
          <Link
            key={key}
            href={`/entities?${new URLSearchParams({ datasetId, entityType: key })}`}
            className="group flex items-center gap-2 text-sm text-muted-foreground transition-colors hover:text-foreground"
          >
            <Icon className={cn("size-4", textClass)} />
            <span className="text-lg font-semibold text-foreground tabular-nums group-hover:text-primary">
              {count.toLocaleString()}
            </span>
            {(count === 1 ? ENTITY_TYPE_META[key as EntityType].label : entityTypePlural(key)).toLowerCase()}
          </Link>
        );
      })}
    </section>
  );
}

/** Queued, failed and so on, in the words of someone waiting for it. */
const WORDS: Record<RunStatus, string> = {
  queued: "Waiting",
  running: "Working…",
  cancelling: "Pausing…",
  cancelled: "Paused",
  stopped: "Paused",
  completed: "Done",
  failed: "Failed",
};

const isPaused = ({ status }: PlanRun) => status === "cancelled" || status === "stopped";

/** How far a step is, or how long it took with loading its models. */
function stateOf(step: PlanRun, share: number | undefined, isBlocked: boolean): string {
  const percent = share && `${Math.floor(share * 100)}%`;
  if (isBlocked) return "Not run";
  if (step.status === "completed" && step.durationSeconds !== null) {
    return timeText(Math.max(step.durationSeconds + (step.startupSeconds ?? 0), 1));
  }
  if (step.status === "running") return percent || runningWord(share);
  if (isPaused(step) && !share) return WORDS.queued;
  return isPaused(step) && percent && share < 1 ? `Paused at ${percent}` : WORDS[step.status];
}

/** Every analytic chosen for a dataset with how far it is, and what they have found. */
export function ProcessingProgress({ datasetId, plans }: { datasetId: string; plans: RunPlan[] }) {
  const { isRunning, steps } = datasetState(plans);
  const { data: progress } = useEnrichmentProgress(datasetId, { isLive: isRunning });
  const { data: config } = useEnrichmentConfig();
  /** Across several plans, which each count their steps from zero. The ones that finish a run come last. */
  const placeOf = ({ stepType }: PlanRun) => (config ? config.pipelineOrder.indexOf(stepType) + 1 || Infinity : 0);
  const [infoOf, setInfoOf] = useState<string | null>(null);
  const blocked = new Set(plans.flatMap((plan) => [...blockedSteps(latestSteps([plan]))]));
  const rows = steps
    .filter((step) => !STAGING_STEPS.has(step.stepType))
    .sort((a, b) => (placeOf(a) === placeOf(b) ? a.position - b.position : placeOf(a) - placeOf(b)))
    .map((step) => {
      const { share, detail } = stepProgress(
        step,
        progress?.find((entry) => entry.enrichmentType === step.stepType)
      );
      return { step, share, detail, state: stateOf(step, share, blocked.has(step.id)) };
    });
  const open = rows.find(({ step }) => step.stepType === infoOf);

  return (
    <div className="mt-4 space-y-4">
      <FoundSoFar datasetId={datasetId} isLive={isRunning} />
      <AnalyticList label="Analytics" headings={["What it does", "Files", "Time"]}>
        {rows.map(({ step, share, detail, state }) => {
          const isBlocked = blocked.has(step.id);
          const isWaiting = step.status === "queued" || (isPaused(step) && !share);
          return (
            <AnalyticRow
              key={step.id}
              type={step.stepType}
              lead={
                RUN_STATUS_ICON[
                  isBlocked ? "cancelled" : isWaiting ? "queued" : isPaused(step) ? "stopped" : step.status
                ]
              }
              isOn={LIVE.includes(step.status) || step.status === "completed"}
              isLive={LIVE.includes(step.status)}
              about={
                step.status === "failed" && step.errorMessage ? (
                  <span className="text-destructive">{errorLine(step.errorMessage)}</span>
                ) : isBlocked ? (
                  "It needs an analytic that didn't finish."
                ) : (
                  stepDescription(step.stepType)
                )
              }
              amount={isWaiting ? undefined : detail}
              time={state}
              onInfo={() => setInfoOf(step.stepType)}
            />
          );
        })}
      </AnalyticList>
      {open && (
        <AnalyticInfo
          type={open.step.stepType}
          order={rows.map(({ step }) => step.stepType)}
          facts={[
            {
              label: "Status",
              value: open.step.status === "completed" ? `Done, took ${open.state.toLowerCase()}` : open.state,
            },
            ...(open.detail ? [{ label: "In this dataset", value: open.detail }] : []),
          ]}
          onOpen={setInfoOf}
          onClose={() => setInfoOf(null)}
        />
      )}
    </div>
  );
}
