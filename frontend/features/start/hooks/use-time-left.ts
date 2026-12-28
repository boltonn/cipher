import { useEnrichmentConfig, useEnrichmentEstimates } from "@/features/datasets/api";
import type { PlanRun } from "@/features/runs/types";
import { NO_CHOICES, stepsToEstimate, totalTime } from "@/features/start/utils";

/** The time these steps, running or still to run, take from now; counted again as they go on. */
export function useTimeLeft({ datasetId, steps }: { datasetId: string; steps: PlanRun[] }) {
  const isRunning = steps.length > 0;
  const { data: config } = useEnrichmentConfig();
  const { data } = useEnrichmentEstimates(isRunning ? datasetId : undefined, {
    isLive: isRunning,
    steps: stepsToEstimate({
      ...NO_CHOICES,
      options: Object.fromEntries(steps.map((step) => [step.stepType, step.parameters])),
    }),
    isOcrPlanned: steps.some((step) => step.stepType === "ocr"),
  });
  if (!isRunning || !data || !config) return undefined;
  const statusOf = new Map(steps.map((step) => [step.stepType, step.status]));
  const estimates = data.items
    .filter((it) => statusOf.has(it.enrichmentType))
    .map((it) => (statusOf.get(it.enrichmentType) === "queued" ? it : { ...it, startupSeconds: 0 }));
  return { ...totalTime(estimates, config), dateGenerated: data.dateGenerated };
}
