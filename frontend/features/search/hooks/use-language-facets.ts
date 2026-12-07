import { useQuery } from "@tanstack/react-query";
import { searchService } from "../api";

/** Detected passage languages with file counts, for the search language filter. */
export function useLanguageFacets(datasetIds: string[]) {
  return useQuery({
    queryKey: ["search", "language-facets", datasetIds],
    queryFn: () => searchService.languageFacets(datasetIds.length ? datasetIds : undefined),
    staleTime: 60_000,
  });
}
