import { useRouter } from "next/navigation";
import { useRunSearch } from "../api";
import { type HandoffTarget, handOff } from "../handoff";
import type { LaneName, OverviewFilters, OverviewRequest } from "../types";

export const EMPTY_FILTERS: OverviewFilters = {
  entityIds: [],
  entityGroups: [],
  filetypeGroups: [],
  dateFrom: null,
  dateTo: null,
};

/** The lanes with a page of their own; file names and places have none that takes a query. */
export type LanePage = Exclude<LaneName, "files" | "places">;

const SEE_ALL: Record<LanePage, { href: string; target: HandoffTarget }> = {
  text: { href: "/search/text", target: "text" },
  entities: { href: "/entities", target: "entities" },
  images: { href: "/images", target: "images" },
  events: { href: "/events", target: "events" },
  faces: { href: "/faces", target: "faces" },
};

/**
 * What the search page can do from `current` (the search on screen, or the empty one before it):
 * run a new query, narrow with filters (a new search whose parent is this one, so Back undoes it),
 * or hand the query to a lane's own page.
 */
export function useSearchActions(current: OverviewRequest & { searchId?: string; imageQuery?: string | null }) {
  const router = useRouter();
  const runSearch = useRunSearch();

  // No parent: typing a new query starts a new trail, only narrowing continues one.
  const search = (query: string) =>
    runSearch.mutate({ query, datasetIds: current.datasetIds, filters: current.filters });

  const narrow = (filters: Partial<OverviewFilters>) =>
    runSearch.mutate({
      query: current.query,
      datasetIds: current.datasetIds,
      filters: {
        ...current.filters,
        ...filters,
        entityIds: [...new Set([...current.filters.entityIds, ...(filters.entityIds ?? [])])],
        entityGroups: [...(current.filters.entityGroups ?? []), ...(filters.entityGroups ?? [])],
        filetypeGroups: [...new Set([...current.filters.filetypeGroups, ...(filters.filetypeGroups ?? [])])],
      },
      parentId: current.searchId,
    });

  const replaceFilters = (filters: OverviewFilters) =>
    runSearch.mutate({ ...current, filters, parentId: current.searchId });

  const seeAll = (lane: LanePage, options?: { personIds?: string[] }) => {
    const { href, target } = SEE_ALL[lane];
    const query = target === "images" ? (current.imageQuery ?? current.query) : current.query;
    handOff({ target, query, datasetIds: current.datasetIds, filters: current.filters, ...options });
    router.push(href);
  };

  /** Open a type's own page with whatever is typed; faces have no text search, so theirs opens unfiltered. */
  const openType = (lane: LanePage, draft: string) => {
    const { href, target } = SEE_ALL[lane];
    const query = lane === "faces" ? "" : draft.trim();
    handOff({ target, query, datasetIds: current.datasetIds, filters: current.filters });
    router.push(href);
  };

  return { search, openType, narrow, replaceFilters, seeAll, isSearching: runSearch.isPending };
}
