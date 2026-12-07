"use client";
import { graphService } from "@/features/graph/api";
import type {
  RelationshipEvidencePage,
  RelationshipEvidenceParameters,
} from "@/features/graph/types";
import { useInfiniteQuery } from "@tanstack/react-query";

/** The files, photos and decisions behind one relationship, newest first. */
export function useRelationshipEvidence(
  params: Omit<RelationshipEvidenceParameters, "page">,
  { enabled = true }: { enabled?: boolean } = {}
) {
  return useInfiniteQuery<RelationshipEvidencePage, Error>({
    queryKey: ["relationship-evidence", params],
    queryFn: ({ pageParam = 1 }) =>
      graphService.relationshipEvidence({
        ...params,
        page: pageParam as number,
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage) =>
      lastPage.hasMore ? lastPage.page + 1 : undefined,
    enabled,
  });
}
