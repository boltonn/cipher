/** Run plans: steps an admin queues for `cipher worker`. Mirrors `cipher.schemas.ingestion.run_plan`. */

import type { FiletypeSelection } from "@/features/datasets/request-types";

export type RunStatus = "queued" | "running" | "cancelling" | "cancelled" | "completed" | "failed" | "stopped";

export type StepPool = "cpu" | "gpu";

/** An analytic (`textExtraction`, ...), `staging`, or a follow-up step (`entityResolution`, ...). */
export type StepType = string;

export const STAGING = "staging";
export const ENTITY_RESOLUTION = "entityResolution";

export interface PlanStepInput {
  stepType: StepType;
  parameters?: Record<string, unknown>;
}

export interface RunPlanCreate {
  datasetId: string;
  note?: string;
  /** Limit every step to these files, on top of its own options. */
  filetypeSelection?: FiletypeSelection | null;
  steps: PlanStepInput[];
}

export interface CodeVersion {
  branch: string | null;
  sha: string | null;
  lockHash: string | null;
}

/** Where a step runs: `tail -f <log>` / `ps -g <pid>` on that host. */
export interface StepProcess {
  host: string;
  workerPid: number;
  pid: number;
  log: string;
  gpu: string | null;
}

export interface PlanRun {
  id: string;
  stepType: StepType;
  command: string;
  status: RunStatus;
  position: number;
  pool: StepPool;
  services: string[];
  dependsOn: StepType[];
  parameters: Record<string, unknown>;
  worker: string | null;
  process: StepProcess | null;
  unit: string | null;
  unitCount: number;
  progress: Record<string, unknown> | null;
  errorMessage: string | null;
  /** The last lines the step printed, refreshed by its worker while it runs. */
  logTail: string | null;
  dateHeartbeat: string | null;
  dateStarted: string | null;
  dateCompleted: string | null;
  durationSeconds: number | null;
  /** Loading its models before `dateStarted`, not part of `durationSeconds`. */
  startupSeconds: number | null;
  ranOn: CodeVersion | null;
  isVersionMismatch: boolean;
}

export interface RunPlan {
  planId: string;
  datasetId: string;
  status: RunStatus;
  note: string | null;
  /** The files its newest steps were limited to; null for every file. */
  filetypeSelection: FiletypeSelection | null;
  queuedByName: string | null;
  approvedOn: CodeVersion | null;
  dateCreated: string;
  dateApproved: string | null;
  steps: PlanRun[];
}
