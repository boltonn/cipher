/** The guided start. Mirrors `cipher.schemas.ingestion.start`. */

import type { RunStatus, StepType } from "@/features/runs/types";

export interface CheckedStep {
  stepType: StepType;
  status: RunStatus;
  errorMessage: string | null;
}

export interface ComputerCheck {
  dateCreated: string;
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
  check: ComputerCheck | null;
}

export interface DriveFolder {
  name: string;
  path: string;
}

export interface DriveListing {
  path: string;
  name: string;
  /** The folder above; null at the list of drives. */
  parent: string | null;
  folders: DriveFolder[];
  fileCount: number;
}

export interface StartRequest {
  name: string;
  path: string;
}
