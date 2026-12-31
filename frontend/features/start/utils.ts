import { metaFor, unitNoun } from "@/features/datasets/enrichment-steps";
import {
  allPrerequisites,
  formatRange,
  type EnrichmentConfig,
  type EnrichmentEstimate,
  type EnrichmentWorkload,
  type EstimateAssumptions,
  type EstimateRequest,
  type FiletypeSelection,
  type ParamValues,
} from "@/features/datasets/request-types";
import type { EnrichmentProgress, FiletypeBreakdownItem, SweepStep } from "@/features/datasets/types";
import { filetypeLabel } from "@/features/files/lib/filetype-tree";
import {
  ENTITY_RESOLUTION,
  REMAINING_FILES,
  STAGING,
  type PlanRun,
  type PlanStepInput,
  type RunPlan,
} from "@/features/runs/types";
import { LIVE, stagingProgress, type LargeFiles } from "@/features/runs/utils";
import type { CheckedStep, DriveFolder, DriveSummary } from "@/features/start/types";
import { formatBytes } from "@/lib/utils";
import { addSeconds, format, isSameDay, parseISO } from "date-fns";

const DATASET_PROFILE = "datasetProfile";

/** What staging runs: listing and identifying the files, then the ones inside archives. */
export const STAGING_STEPS: ReadonlySet<string> = new Set([STAGING, "archiveExtraction"]);

/** The steps added after the chosen analytics: they make the results browsable, and stage what was left for last. */
export const FINISHING_STEPS: ReadonlySet<string> = new Set([ENTITY_RESOLUTION, DATASET_PROFILE, REMAINING_FILES]);

export const stepLabel = (stepType: string) =>
  stepType === STAGING
    ? "Staging files"
    : stepType === ENTITY_RESOLUTION
      ? "Entity resolution"
      : stepType === DATASET_PROFILE
        ? "Overview"
        : stepType === REMAINING_FILES
          ? "Remaining files"
          : metaFor(stepType).label;

/** The parts of the backend's `NVIDIA GeForce RTX 5090 Laptop GPU 24 GB · Intel(R) Core(TM) Ultra 9 · 24 threads · 32 GB`. */
export function describeComputer(computer: string): { gpu: string | null; processor: string; memory: string } {
  const parts = computer
    .split(" · ")
    .map((part) =>
      part.replace(/\((R|TM)\)/g, "").replace(/NVIDIA |GeForce |Intel |AMD | Laptop GPU| CPU| Processor/g, "")
    );
  const threads = parts.findIndex((part) => part.endsWith(" threads"));
  const gpus = parts.slice(0, Math.max(threads - 1, 0));
  return {
    gpu: gpus.length && gpus[0] !== "no GPU" ? gpus.join(" + ") : null,
    processor: parts[threads - 1] ?? computer,
    memory: parts[threads + 1] ?? "",
  };
}

/** `931 GB`, `1.8 TB`: a drive's size, without decimals that say nothing. */
export const formatCapacity = (bytes: number) => formatBytes(bytes, bytes >= 1024 ** 4 ? 1 : 0);

/** The folders open inside a connected drive; closes when it is unplugged. With none chosen, the only drive there is. */
export function openTrailOf(trail: DriveFolder[], connected: DriveFolder[]): DriveFolder[] {
  const open = trail.length || connected.length !== 1 ? trail : connected;
  return connected.some((drive) => drive.path === open[0]?.path) ? open : [];
}

/** The folder to process: the chosen one, or everything in the open one. */
export const folderToProcess = (open: DriveFolder[], chosen: DriveFolder | null): DriveFolder | undefined => {
  const everything = open.at(-1);
  return chosen && everything && chosen.path.startsWith(`${everything.path}/`) ? chosen : everything;
};

/** `name`, or `name 2`, `name 3`... when a dataset already has it. */
export function freeName(name: string, taken: ReadonlySet<string>): string {
  if (!taken.has(name)) return name;
  let number = 2;
  while (taken.has(`${name} ${number}`)) number += 1;
  return `${name} ${number}`;
}

/** One of the analytics the user chose, not a step that always runs before or after them. */
export const isAnalytic = ({ stepType }: PlanRun) => !STAGING_STEPS.has(stepType) && !FINISHING_STEPS.has(stepType);

export type DatasetStatus =
  | "notStarted"
  | "staging"
  | "waiting"
  | "running"
  | "pausing"
  | "paused"
  | "failed"
  | "complete";

/** Where a dataset is: what runs on it now, or how everything ever run on it ended. */
export function datasetState(plans: RunPlan[] = []) {
  const active = plans.filter((plan) => unfinishedSteps(latestSteps([plan])).length > 0);
  const toRun = active.flatMap((plan) => unfinishedSteps(latestSteps([plan])));
  const steps = latestSteps(plans);
  const chosen = steps.filter(isAnalytic);
  const live = steps.filter((step) => LIVE.includes(step.status));
  /** Between two steps nothing runs for a moment: the next one, about to start. */
  const current = live.length ? live : toRun.slice(0, 1);
  const incomplete = steps.filter((step) => step.status !== "completed");
  const failed = active.length ? [] : incomplete.filter((step) => step.status === "failed");

  const status = ((): DatasetStatus => {
    if (active.length) {
      if (active.every((plan) => plan.steps.every((step) => step.status === "queued"))) return "waiting";
      if (live.length && live.every((step) => step.status === "cancelling")) return "pausing";
      return current.every((step) => STAGING_STEPS.has(step.stepType)) ? "staging" : "running";
    }
    if (failed.length) return "failed";
    if (incomplete.length) return "paused";
    return steps.some((step) => !STAGING_STEPS.has(step.stepType)) ? "complete" : "notStarted";
  })();

  return {
    status,
    isRunning: active.length > 0,
    /** Something runs on it at this moment, or is about to. */
    isLive: active.length > 0 && status !== "waiting",
    /** The plans with something left to run by itself, and that. */
    active,
    toRun,
    /** The plans to queue again to finish what was paused or failed. */
    resumable: active.length ? [] : plans.filter((plan) => plan.steps.some((step) => incomplete.includes(step))),
    steps,
    current,
    failed,
    /** How many are done of all steps, staging included. */
    stepsDone: steps.length - incomplete.length,
    /** How many of the chosen analytics are done. */
    done: chosen.filter((step) => step.status === "completed").length,
    total: chosen.length,
  };
}

/** Staged, with nothing run on it yet: its analytics are the next thing to choose. */
export const isReady = (plans: RunPlan[]) => plans.length > 0 && datasetState(plans).status === "notStarted";

/** Where a dataset's analytics are chosen and followed. */
export const analyticsHref = (datasetId: string) => `/datasets/${datasetId}/analytics`;

/** What a click on a dataset opens: its results once complete, before that its analytics. */
export const datasetHref = (datasetId: string, plans: RunPlan[]): string =>
  !plans.length || datasetState(plans).status === "complete" ? `/datasets/${datasetId}` : analyticsHref(datasetId);

export const fileCount = (count: number) => `${count.toLocaleString()} ${count === 1 ? "file" : "files"}`;

/** `17 QT, 3 MP4`: how many of each filetype, without the ones there are fewest of. */
export const typesText = (items: FiletypeBreakdownItem[], most = 3) =>
  items
    .slice(0, most)
    .map(({ filetype, count }) => `${count.toLocaleString()} ${filetypeLabel(filetype)}`)
    .join(", ") + (items.length > most ? " and others" : "");

/** `12 of 14 analytics`, or `14 analytics` once they are all done. */
export function analyticCount(done: number, total: number): string {
  const all = `${total} ${total === 1 ? "analytic" : "analytics"}`;
  return done === total ? all : `${done} of ${all}`;
}

/** Seconds something was running, loading its models included: side by side counts once, pauses don't count. */
export function timeSpent(steps: PlanRun[]): number {
  const runs = steps
    .flatMap(({ dateStarted, dateCompleted, startupSeconds }) =>
      dateStarted && dateCompleted
        ? [{ from: Date.parse(dateStarted) - (startupSeconds ?? 0) * 1000, to: Date.parse(dateCompleted) }]
        : []
    )
    .sort((a, b) => a.from - b.from);
  let [spent, until] = [0, 0];
  for (const { from, to } of runs) {
    spent += Math.max(0, to - Math.max(from, until));
    until = Math.max(until, to);
  }
  return spent / 1000;
}

/** How fast a step was in the system check: `34 files/s`, or `2.3 s per image` for a slow one. */
export function speedOf({ unit, unitCount, durationSeconds }: CheckedStep): string | undefined {
  if (!unitCount || !durationSeconds) return undefined;
  const perSecond = unitCount / durationSeconds;
  if (perSecond < 1) return `${(1 / perSecond).toFixed(1)} s per ${unitNoun(unit, 1)}`;
  const rounded = perSecond < 10 ? Math.round(perSecond * 10) / 10 : Math.round(perSecond);
  return `${rounded.toLocaleString()} ${unitNoun(unit, 2)}/s`;
}

/** How a kind of drive slows staging down, which reads every file in full: how fast it reads, and finds each file. */
const DRIVE_SPEEDS = [
  { label: "On an SSD", bytesPerSecond: 1e9, secondsPerFile: 0 },
  { label: "On a USB hard disk", bytesPerSecond: 1.2e8, secondsPerFile: 0.01 },
];
/** To work out what a file is, while the system check hasn't measured it. */
const SECONDS_TO_IDENTIFY = 0.002;

/** Roughly how long staging takes from a fast and from a slow drive. */
export function stagingTimes(
  { fileCount, sizeBytes, readLastCount, readLastBytes }: DriveSummary,
  checked: CheckedStep | undefined
) {
  const identify =
    checked?.unitCount && checked.durationSeconds ? checked.durationSeconds / checked.unitCount : SECONDS_TO_IDENTIFY;
  return DRIVE_SPEEDS.map(({ label, bytesPerSecond, secondsPerFile }) => ({
    label,
    seconds: (fileCount - readLastCount) * (identify + secondsPerFile) + (sizeBytes - readLastBytes) / bytesPerSecond,
  }));
}

/** Before this, how fast it has gone says little. */
const SECONDS_TO_JUDGE_SPEED = 3;

/** Seconds until every file is staged, by how fast it has gone up to now. */
export function stagingTimeLeft(step: PlanRun): number | undefined {
  const { total, identified, alreadyStaged, unreadable, bytesRead, totalBytes, seconds } = stagingProgress(step);
  if (seconds < SECONDS_TO_JUDGE_SPEED) return undefined;
  const byFiles = total && identified ? (total - alreadyStaged - unreadable - identified) / identified : undefined;
  const byBytes = totalBytes && bytesRead ? (totalBytes - bytesRead) / bytesRead : undefined;
  const rest = byBytes ?? byFiles;
  return rest === undefined ? undefined : rest * seconds;
}

/** What went wrong, from a step's output: a traceback's last line, without the name of the exception. */
export const errorLine = (message: string) =>
  (message.trim().split("\n").at(-1) ?? "").trim().replace(/^[\w.]*(Error|Exception|Interrupt): /, "");

export const isStagingPlan = (plan: RunPlan) => plan.steps.some((step) => step.stepType === STAGING);

/** What the user changed: the ticks (null: none yet), options, and what the time assumes. */
export interface Choices {
  /** Those that need one that isn't ticked don't run (`runnable`). */
  picked: ReadonlySet<string> | null;
  options: Readonly<Record<string, ParamValues>>;
  /** What the user expects of these files, where that isn't what is taken by itself. */
  assumptions: Partial<EstimateAssumptions>;
  /** The only files any of them may read; null for all, undefined while the last choice stands. */
  files?: FiletypeSelection | null;
}

export const NO_CHOICES: Choices = { picked: null, options: {}, assumptions: {} };

/** The analytics that read only the files that look like what they are after, and the share assumed to. */
export const ASSUMED_SHARE: Readonly<Record<string, "identityDocuments" | "imagesWithEmblem">> = {
  identityDocument: "identityDocuments",
  emblemDetection: "imagesWithEmblem",
};

/** They save files or text for others to read. */
const ADDS_TO_READ = ["textExtraction", "imageExtraction", "ocr"];

/** What to estimate with: the options and assumptions the user changed, and what isn't going to run. */
export function estimateRequest({ picked, options, assumptions }: Choices): EstimateRequest {
  return {
    steps: Object.keys(options)
      .sort()
      .map((stepType) => ({ stepType, parameters: options[stepType] })),
    leftOut: picked ? ADDS_TO_READ.filter((type) => !picked.has(type)) : [],
    assumptions,
  };
}

/** `assumptions` with one of them changed, or back to what is taken by itself. */
export function assume(
  assumptions: Partial<EstimateAssumptions>,
  key: keyof EstimateAssumptions,
  value: number | undefined
): Partial<EstimateAssumptions> {
  const { [key]: _, ...others } = assumptions;
  return value === undefined ? others : { ...others, [key]: value };
}

/** The large files staging left for last, until they are staged too. */
export function filesLeft(plans: RunPlan[]): LargeFiles | null {
  const byType = new Map(latestSteps(plans).map((step) => [step.stepType, step]));
  const staging = byType.get(STAGING);
  const large = staging && stagingProgress(staging).large;
  return large?.isLeft && byType.get(REMAINING_FILES)?.status !== "completed" ? large : null;
}

/** The analytics to queue with their options, plus the finishing steps. */
export function stepsToQueue(chosen: string[], options: Choices["options"], hasFilesLeft: boolean): PlanStepInput[] {
  const finishing = [
    ...(chosen.includes("entityExtraction") ? [ENTITY_RESOLUTION] : []),
    DATASET_PROFILE,
    ...(hasFilesLeft ? [REMAINING_FILES] : []),
  ];
  return [...chosen, ...finishing].map((stepType) => ({ stepType, parameters: options[stepType] }));
}

/** A time by itself, not "about": `45 sec`, `2 to 6 min`, `Up to 6 hours`. */
export function timeText(low: number, high = low): string {
  if (high < 1) return "Under 1 sec";
  const text = formatRange(low, high).replace("~", "");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Its time can't be known yet: the files it reads are still to be picked out, by another analytic. */
export const isUncounted = ({ eligible }: EnrichmentEstimate) =>
  !eligible.estimable || (!eligible.isCounted && eligible.assumedUnits === null);

/** Ticked to begin with: everything but what is done on demand, one file at a time. */
export const tickedAtFirst = (offered: EnrichmentEstimate[]): Set<string> =>
  new Set(offered.map((it) => it.enrichmentType).filter((type) => !metaFor(type).isOnDemand));

/**
 * Seconds until the last of these is over. The processor and the graphics card each run one at a time, side by side;
 * one that calls the language model takes both, as that fills the graphics card.
 */
function secondsToFinish(
  estimates: EnrichmentEstimate[],
  secondsOf: (estimate: EnrichmentEstimate) => number | null,
  { pools, dependencies, runsAfter }: EnrichmentConfig
): number {
  const waiting = new Map(estimates.map((it) => [it.enrichmentType, it]));
  const endOf = new Map<string, number>();
  const freeFrom = { cpu: 0, gpu: 0 };
  const poolsOf = ({ enrichmentType, eligible }: EnrichmentEstimate) =>
    eligible.unit === "llmFile" ? (["cpu", "gpu"] as const) : [pools[enrichmentType]];
  const startOf = (it: EnrichmentEstimate) => {
    const before = [...(dependencies[it.enrichmentType] ?? []), ...(runsAfter[it.enrichmentType] ?? [])];
    const ends = before.map((other) => (waiting.has(other) ? Infinity : (endOf.get(other) ?? 0)));
    return Math.max(...poolsOf(it).map((pool) => freeFrom[pool]), ...ends);
  };
  while (waiting.size) {
    const next = [...waiting.values()].reduce((first, other) => (startOf(other) < startOf(first) ? other : first));
    const end = startOf(next) + (secondsOf(next) ?? 0);
    waiting.delete(next.enrichmentType);
    endOf.set(next.enrichmentType, end);
    for (const pool of poolsOf(next)) freeFrom[pool] = end;
  }
  return Math.max(0, ...endOf.values());
}

/** The time these analytics take together; of those whose files can't be counted yet, only what they take to start. */
export function totalTime(estimates: EnrichmentEstimate[], config: EnrichmentConfig) {
  return {
    low: secondsToFinish(estimates, (it) => it.lowSeconds ?? it.startupSeconds, config),
    high: secondsToFinish(estimates, (it) => it.highSeconds ?? it.startupSeconds, config),
    isKnown: estimates.some((it) => it.estimateSeconds !== null),
    uncounted: estimates.filter(isUncounted),
    untimed: estimates.filter((it) => !isUncounted(it) && it.eligible.unitCount > 0 && it.estimateSeconds === null),
  };
}

/** `72 images`, or `24 to 96 pages` while part of them may not need work. */
export function amountToRead({
  unit,
  unitCount,
  certainUnits,
  assumedUnits,
  expectedUnits,
}: EnrichmentWorkload): string {
  const many = unitNoun(unit, 2);
  const most = unitCount.toLocaleString();
  if (assumedUnits !== null) return `About ${assumedUnits.toLocaleString()} of ${most} ${many}`;
  if (certainUnits === null || certainUnits >= unitCount) {
    return `${expectedUnits ? "About " : ""}${most} ${unitNoun(unit, unitCount)}`;
  }
  return certainUnits ? `${certainUnits.toLocaleString()} to ${most} ${many}` : `Up to ${most} ${many}`;
}

/** When something that takes `seconds` from `from` is over: `2:35 PM`, with the day once it isn't today. */
export function finishTime(from: string, seconds: number): string {
  const end = addSeconds(parseISO(from), seconds);
  return format(end, isSameDay(end, parseISO(from)) ? "h:mm a" : "EEE, MMM d, h:mm a");
}

/** Which analytics can be run here, and what each needs. */
interface Offer {
  offered: ReadonlySet<string>;
  dependencies: Record<string, string[]>;
}

const offeredNeeds = (type: string, { offered, dependencies }: Offer) =>
  allPrerequisites(dependencies, type).filter((needed) => offered.has(needed));

/** The ticked analytics that can run: without the ones that need one that isn't ticked. */
export const runnable = (ticked: ReadonlySet<string>, offer: Offer): Set<string> =>
  new Set([...ticked].filter((type) => offeredNeeds(type, offer).every((needed) => ticked.has(needed))));

/** `ticked` with `type` switched: on brings what it needs. What needs it goes off with it, and comes back with it. */
export function toggleAnalytic(ticked: ReadonlySet<string>, type: string, offer: Offer): Set<string> {
  const chosen = runnable(ticked, offer);
  if (chosen.has(type)) return new Set([...ticked].filter((other) => other !== type));
  const needs = offeredNeeds(type, offer);
  return new Set([...(needs.every((needed) => chosen.has(needed)) ? ticked : chosen), ...needs, type]);
}

/** The newest run of each step in these plans, which come newest first; a retry repeats the row it replaces. */
export function latestSteps(plans: RunPlan[]): PlanRun[] {
  const byType = new Map(plans.toReversed().flatMap((plan) => plan.steps.map((step) => [step.stepType, step])));
  return [...byType.values()].sort((a, b) => a.position - b.position);
}

/** The ids of a plan's queued steps that can't start, because one they require ended without completing. */
export function blockedSteps(steps: PlanRun[]): Set<string> {
  const byType = new Map(steps.map((step) => [step.stepType, step]));
  const isDead = (step: PlanRun): boolean =>
    step.status === "queued"
      ? step.requires.some((type) => {
          const before = byType.get(type);
          return !!before && isDead(before);
        })
      : step.status !== "completed" && !LIVE.includes(step.status);
  return new Set(steps.filter((step) => step.status === "queued" && isDead(step)).map((step) => step.id));
}

/** The steps that are running or still to run, without the ones that can't start any more. */
export function unfinishedSteps(steps: PlanRun[]): PlanRun[] {
  const blocked = blockedSteps(steps);
  return steps.filter((step) => LIVE.includes(step.status) || (step.status === "queued" && !blocked.has(step.id)));
}

/** How far a step is: 0 to 1 once what it goes through is counted, and in words. */
export function stepProgress(step: PlanRun, progress: EnrichmentProgress | undefined) {
  if (step.stepType === STAGING || step.stepType === REMAINING_FILES) {
    const { identified, unreadable, bytesRead, totalBytes, ...staging } = stagingProgress(step);
    // of the remaining files, the ones staged before are not worth counting again
    const before = step.stepType === STAGING ? 0 : staging.alreadyStaged;
    const total = staging.total && staging.total - before;
    const done = identified + staging.alreadyStaged - before + unreadable;
    // a bucket is listed while it is read
    if (!total) {
      const read = bytesRead ? ` · ${formatBytes(bytesRead)} read` : "";
      return { share: undefined, detail: done || read ? `${fileCount(done)} so far${read}` : "Counting the files" };
    }
    const files = done ? `${done.toLocaleString()} of ${fileCount(total)}` : fileCount(total);
    return totalBytes
      ? {
          share: bytesRead / totalBytes,
          detail: `${files} · ${formatBytes(bytesRead)} of ${formatBytes(totalBytes)} read`,
        }
      : { share: done / total, detail: files };
  }
  if (step.stepType === ENTITY_RESOLUTION) {
    const parts = (step.progress?.steps ?? []) as SweepStep[];
    const shareOf = ({ status, done, total }: SweepStep) => (status === "completed" ? 1 : total ? done / total : 0);
    return {
      share: parts.length ? parts.reduce((sum, part) => sum + shareOf(part), 0) / parts.length : undefined,
      detail: parts.find((part) => part.status === "running")?.label,
    };
  }
  if (!progress?.total) return { share: undefined, detail: undefined };
  const handled = progress.total - (progress.counts.pending ?? 0) - (progress.counts.processing ?? 0);
  return {
    share: handled / progress.total,
    detail:
      handled === progress.total
        ? fileCount(progress.total)
        : handled
          ? `${handled.toLocaleString()} of ${fileCount(progress.total)}`
          : undefined,
  };
}

/** For a step that runs but can't say how far it is: loading its models, or going through everything at once. */
export const runningWord = (share: number | undefined) => (share === 0 ? "Starting…" : "Working…");
