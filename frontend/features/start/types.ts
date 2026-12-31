/** The guided start. Mirrors `cipher.schemas.ingestion.start`. */

import type { FiletypeBreakdownItem } from "@/features/datasets/types";
import type { RunStatus, StepType } from "@/features/runs/types";

export interface CheckedStep {
  stepType: StepType;
  status: RunStatus;
  /** What `unitCount` counts: files, images, pages. */
  unit: string;
  unitCount: number;
  /** The time that took, loading its models left out. */
  durationSeconds: number | null;
  errorMessage: string | null;
}

export interface ComputerCheck {
  /** Null while there hasn't been one: the steps are then the ones it will run. */
  dateCreated: string | null;
  steps: CheckedStep[];
}

export interface StartStatus {
  /** Data drives can be browsed from the app (the backend's `DRIVES_DIR` is set). */
  isAvailable: boolean;
  computer: string;
  hasGpu: boolean;
  /** Not plugged in: far slower, so the check waits for the charger. */
  isOnBattery: boolean;
  /** Estimates come from this computer's own timings. */
  isTimed: boolean;
  isChecking: boolean;
  /** An analytic has finished on real files; until then the menu is hidden. */
  hasResults: boolean;
  check: ComputerCheck;
}

export interface DriveFolder {
  name: string;
  path: string;
  dateModified: string | null;
  /** A drive's size and the space left on it; null for the folders inside. */
  totalBytes: number | null;
  freeBytes: number | null;
}

export interface DriveFile {
  name: string;
  /** From the name alone: the real type is read once the folder is processed. */
  filetype: string;
  filetypeGroup: string;
  sizeBytes: number;
  dateModified: string;
}

export interface DriveListing {
  path: string;
  name: string;
  /** The folder above; null at the list of drives. */
  parent: string | null;
  folders: DriveFolder[];
  /** The first files directly in it, by name; `fileCount` counts them all. */
  files: DriveFile[];
  fileCount: number;
}

/** Everything in a folder and the folders inside it. */
export interface DriveSummary {
  fileCount: number;
  sizeBytes: number;
  byFiletypeGroup: FiletypeBreakdownItem[];
  /** Large files no analytic reads, such as videos, which are read after the analytics. */
  readLastCount: number;
  readLastBytes: number;
  /** False when it holds too much to count in a few seconds: the numbers are "at least". */
  isComplete: boolean;
  /** The dataset this folder was already processed as. */
  datasetId: string | null;
}

/** The steps from a new computer to analytics running on a folder, in order. */
export const START_STEPS = ["check", "files", "staging", "analytics"] as const;
export type StartStep = (typeof START_STEPS)[number];

export interface StartRequest {
  name: string;
  path: string;
}
