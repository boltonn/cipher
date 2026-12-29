"use client";

import { useEnrichmentConfig, useEnrichmentProgress } from "@/features/datasets/api";
import { RUN_STATUS_ICON } from "@/features/runs/components/run-status-icon";
import type { PlanRun, RunPlan, RunStatus } from "@/features/runs/types";
import { LIVE } from "@/features/runs/utils";
import { AnalyticInfo } from "@/features/start/components/analytic-info";
import { AnalyticList, AnalyticRow, stepDescription } from "@/features/start/components/analytic-row";
import { findingsText, NOTHING_FOUND } from "@/features/start/findings";
import {
  blockedSteps,
  datasetState,
  errorLine,
  latestSteps,
  runningWord,
  stepLabel,
  stepProgress,
  STAGING_STEPS,
  timeText,
} from "@/features/start/utils";
import { useState } from "react";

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

/** Every analytic chosen for a dataset with how far it is, and what it has found. */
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
  const foundByOpen = open && findingsText(open.step);
  /** The analytics a step can't do without that ended without completing, or were held up by one that did. */
  const missingFor = ({ requires }: PlanRun) =>
    steps
      .filter(({ stepType, status }) => requires.includes(stepType) && status !== "completed")
      .map(({ stepType }) => stepLabel(stepType))
      .join(" and ");

  return (
    <div className="mt-4">
      <AnalyticList label="Analytics" headings={["What it found", "Files", "Time"]}>
        {rows.map(({ step, share, detail, state }) => {
          const isBlocked = blocked.has(step.id);
          const found = findingsText(step);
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
                  `Not run: ${missingFor(step)} didn't finish.`
                ) : found ? (
                  <span className={found === NOTHING_FOUND ? undefined : "text-foreground"}>{found}</span>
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
            ...(foundByOpen ? [{ label: "Found", value: foundByOpen }] : []),
            ...(open.detail ? [{ label: "In this dataset", value: open.detail }] : []),
          ]}
          onOpen={setInfoOf}
          onClose={() => setInfoOf(null)}
        />
      )}
    </div>
  );
}
