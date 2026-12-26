import { metaFor } from "@/features/datasets/enrichment-steps";
import { allPrerequisites, type EnrichmentEstimate } from "@/features/datasets/request-types";
import { ENTITY_RESOLUTION, STAGING, type PlanRun, type PlanStepInput, type RunPlan } from "@/features/runs/types";
import { LIVE } from "@/features/runs/utils";

const DATASET_PROFILE = "datasetProfile";

export const stepLabel = (stepType: string) =>
  stepType === STAGING
    ? "Find files"
    : stepType === ENTITY_RESOLUTION
      ? "Match people and organizations"
      : stepType === DATASET_PROFILE
        ? "Overview"
        : metaFor(stepType).label;

/** The line of a step's output that says what went wrong: a traceback ends with it. */
export const errorLine = (message: string) => message.trim().split("\n").at(-1)?.trim() ?? "";

/** The plan that lists the folder, unpacks its archives and reads its text; the analytics are a plan of their own. */
export const isFindingPlan = (plan: RunPlan) => plan.steps.some((step) => step.stepType === STAGING);

/** The analytics to queue, plus the finishing steps that make their results browsable. */
export function stepsToQueue(chosen: string[]): PlanStepInput[] {
  const finishing = chosen.includes("entityExtraction") ? [ENTITY_RESOLUTION, DATASET_PROFILE] : [DATASET_PROFILE];
  return [...chosen, ...finishing].map((stepType) => ({ stepType }));
}

/** Ticked to begin with: whatever has a time here, or all of it on a computer that has timed nothing. */
export function tickedAtFirst(offered: EnrichmentEstimate[], dependencies: Record<string, string[]>): Set<string> {
  const untimed = new Set(
    offered.filter((it) => it.eligible.estimable && it.estimateSeconds == null).map((it) => it.enrichmentType)
  );
  const isAnythingTimed = offered.some((it) => it.estimateSeconds != null);
  return new Set(
    offered
      .map((it) => it.enrichmentType)
      .filter(
        (type) =>
          !isAnythingTimed || ![type, ...allPrerequisites(dependencies, type)].some((needed) => untimed.has(needed))
      )
  );
}

/** `chosen` with `type` switched: on brings what it needs, off takes what needs it. */
export function toggleAnalytic({
  chosen,
  type,
  offered,
  dependencies,
}: {
  chosen: ReadonlySet<string>;
  type: string;
  offered: ReadonlySet<string>;
  dependencies: Record<string, string[]>;
}): Set<string> {
  const next = new Set(chosen);
  if (chosen.has(type)) {
    next.delete(type);
    for (const other of chosen) if (allPrerequisites(dependencies, other).includes(type)) next.delete(other);
  } else {
    next.add(type);
    for (const needed of allPrerequisites(dependencies, type)) if (offered.has(needed)) next.add(needed);
  }
  return next;
}

/** The newest run of each step (a retry repeats the row it replaces), in step order. */
export function latestSteps(plan: RunPlan | undefined): PlanRun[] {
  const byType = new Map((plan?.steps ?? []).map((step) => [step.stepType, step]));
  return [...byType.values()].sort((a, b) => a.position - b.position);
}

/** Queued steps that can't start, because a step they wait for ended without completing. */
export function blockedSteps(steps: PlanRun[]): Set<string> {
  const byType = new Map(steps.map((step) => [step.stepType, step]));
  const isDead = (step: PlanRun): boolean =>
    step.status === "queued"
      ? step.dependsOn.some((type) => {
          const before = byType.get(type);
          return !!before && isDead(before);
        })
      : step.status !== "completed" && !LIVE.includes(step.status);
  return new Set(steps.filter((step) => step.status === "queued" && isDead(step)).map((step) => step.stepType));
}

/** Seconds left on the unfinished steps, and how many of them have no timing. */
export function timeLeft(steps: PlanRun[], estimates: EnrichmentEstimate[]) {
  const blocked = blockedSteps(steps);
  const waiting = new Set(
    steps
      .filter((step) => LIVE.includes(step.status) || (step.status === "queued" && !blocked.has(step.stepType)))
      .map((step) => step.stepType)
  );
  return estimates.filter((estimate) => waiting.has(estimate.enrichmentType));
}
