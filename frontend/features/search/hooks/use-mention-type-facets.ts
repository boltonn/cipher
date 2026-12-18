import { useQuery } from "@tanstack/react-query";
import { searchService } from "../api";

/** Entity types and selector types written in the text, with how many texts mention each. */
export function useMentionTypeFacets(datasetIds: string[]) {
  return useQuery({
    queryKey: ["search", "mention-type-facets", datasetIds],
    queryFn: () => searchService.mentionTypeFacets(datasetIds.length ? datasetIds : undefined),
    staleTime: 60_000,
  });
}
