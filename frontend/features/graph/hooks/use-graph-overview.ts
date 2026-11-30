"use client";

import { graphService } from "@/features/graph/api";
import { buildOverviewNetwork } from "@/features/graph/lib/build-overview-network";
import type { GraphOverviewParameters } from "@/features/graph/types";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

/** Stored `cipher graph-analytics` results for one dataset, built into a canvas graph once per fetch. */
export function useGraphOverview(params: GraphOverviewParameters | null) {
  return useQuery({
    queryKey: ["graph", "overview", params],
    queryFn: async () => {
      const overview = await graphService.overview(
        params as GraphOverviewParameters
      );
      return { overview, built: buildOverviewNetwork(overview) };
    },
    enabled: !!params?.datasetId,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    // while a recompute is queued or running, check back until the new results land
    refetchInterval: (query) =>
      query.state.data?.overview.pendingRunStatus ? 15_000 : false,
  });
}
