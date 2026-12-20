import { create } from "zustand";
import type { GraphExpand, SearchFilters } from "@/features/search/types";
import type { AssistCitation, OverviewFilters } from "./types";

export type HandoffTarget = "text" | "images" | "entities" | "events" | "faces" | "chat";

export interface SearchHandoff {
  target: HandoffTarget;
  query: string;
  datasetIds?: string[];
  filters?: OverviewFilters;
  /** Faces: the people whose faces the search found. */
  personIds?: string[];
  /** Images: the photo to find look-alikes of. */
  photo?: File;
  /** Faces: the face picked from a photo, and the photo's name. */
  face?: { embedding: number[]; label: string };
  /** Chat: the AI answer the conversation continues from, and its sources. */
  answer?: string;
  citations?: AssistCitation[];
  /** Chat: files to start the composer with, next to `query`; without an `answer` nothing is sent yet. */
  files?: File[];
  /** Chat: `query` was already sent, so it isn't a draft. */
  isSent?: boolean;
  /** Text: run exactly this search (the chat assistant's), instead of mapping overview filters. */
  chunkSearch?: ChunkSearchHandoff;
  at: number;
}

/** One of the chat assistant's searches, as `search_text` reports it in `openAll`. */
export interface ChunkSearchHandoff {
  mode: "keyword" | "semantic" | "hybrid";
  filters: SearchFilters;
  graphExpand?: GraphExpand | null;
  /** Who `graphExpand` is about, for its filter chip. */
  graphExpandLabel?: string | null;
  datasetIds?: string[] | null;
}

const FRESH_MS = 10_000;

/**
 * "See all" from the global search page to a type page, without putting the query in the URL.
 * The target page reads it once in its state initializer. Reading doesn't clear it (React may run
 * initializers twice); it simply goes stale after a few seconds, so a later visit starts clean.
 */
const useHandoffStore = create<{ handoff: SearchHandoff | null; set: (handoff: SearchHandoff | null) => void }>(
  (set) => ({
    handoff: null,
    set: (handoff) => set({ handoff }),
  })
);

/** A search's inclusive `YYYY-MM-DD` days as the ISO timestamps the type pages' date pickers hold. */
export function handoffDates(filters: OverviewFilters | undefined): { dateFrom?: string; dateTo?: string } {
  const at = (day: string | null | undefined, time: string) =>
    day ? new Date(`${day}T${time}`).toISOString() : undefined;
  return { dateFrom: at(filters?.dateFrom, "00:00:00"), dateTo: at(filters?.dateTo, "23:59:59") };
}

export function handOff(handoff: Omit<SearchHandoff, "at">) {
  useHandoffStore.getState().set({ ...handoff, at: Date.now() });
}

export function dropHandoff() {
  useHandoffStore.getState().set(null);
}

/** The pending handoff for `target`, if one was just made; for `useState` initializers. */
export function readHandoff(target: HandoffTarget): SearchHandoff | null {
  const handoff = useHandoffStore.getState().handoff;
  return handoff && handoff.target === target && Date.now() - handoff.at < FRESH_MS ? handoff : null;
}
