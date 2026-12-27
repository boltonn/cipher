import type { DriveFolder, StartStep } from "@/features/start/types";
import { NO_CHOICES, type Choices } from "@/features/start/utils";
import { create } from "zustand";
import { persist } from "zustand/middleware";

interface StartView {
  /** The step open on the home page; null for the first one that isn't done. */
  step: StartStep | null;
  openStep: (step: StartStep | null) => void;
  /** The computer whose system check was skipped, so it isn't offered there again. */
  skippedOn: string | null;
  skipCheck: (computer: string) => void;
  /** The drive and the folders opened inside it: `[]` while choosing a drive. */
  trail: DriveFolder[];
  openTrail: (trail: DriveFolder[]) => void;
  /** The one folder to process of those in the open one; null for everything in it. */
  chosen: DriveFolder | null;
  chooseFolder: (folder: DriveFolder | null) => void;
  /** The dataset getting more analytics than it has run, by id. */
  addingTo: string | null;
  setAddingTo: (datasetId: string | null) => void;
  /** The analytics being chosen, by dataset. */
  choices: Readonly<Record<string, Choices>>;
  setChoices: (datasetId: string, choices: Choices) => void;
}

/** Where someone is in the guided start, kept while they look at another page. */
export const useStartView = create<StartView>()(
  persist(
    (set) => ({
      step: null,
      openStep: (step) => set({ step }),
      skippedOn: null,
      skipCheck: (computer) => set({ skippedOn: computer, step: "files" }),
      trail: [],
      openTrail: (trail) => set({ trail, chosen: null }),
      chosen: null,
      chooseFolder: (chosen) => set({ chosen }),
      addingTo: null,
      setAddingTo: (addingTo) => set({ addingTo }),
      choices: {},
      setChoices: (datasetId, choices) => set((state) => ({ choices: { ...state.choices, [datasetId]: choices } })),
    }),
    { name: "start", partialize: ({ skippedOn }) => ({ skippedOn }) }
  )
);

/** What is being chosen for one dataset, and how to change it. */
export function useChoices(datasetId: string) {
  const choices = useStartView((state) => state.choices[datasetId] ?? NO_CHOICES);
  const setChoices = useStartView((state) => state.setChoices);
  return [choices, (next: Choices) => setChoices(datasetId, next)] as const;
}
