import { useQuery } from "@tanstack/react-query";
import { searchService } from "../api";

/** Filetypes (with their groups) and file counts: of searchable files, or with `attachments` of email attachments. */
export function useFiletypeFacets(datasetIds: string[], { attachments = false }: { attachments?: boolean } = {}) {
  return useQuery({
    queryKey: ["search", "filetype-facets", datasetIds, attachments],
    queryFn: () => searchService.filetypeFacets(datasetIds.length ? datasetIds : undefined, attachments),
    staleTime: 60_000,
  });
}
