"use client";

import { Button } from "@/components/ui/button";
import { InfoHint } from "@/features/graph/components/graph-controls";
import type { GraphOverview } from "@/features/graph/types";
import { runService } from "@/features/runs/api";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { cn } from "@/lib/utils";
import { useMutation } from "@tanstack/react-query";
import { formatDistanceToNow } from "date-fns";
import { Loader2, RefreshCw } from "lucide-react";

export const GRAPH_ANALYTICS_STEP = "graphAnalytics";

/**
 * When communities, layout and outliers were last computed, whether the data has changed since,
 * and (for admins) a button that queues `graph-analytics` for a `cipher worker` to run.
 */
export function ComputeStatus({ overview }: { overview: GraphOverview }) {
  const isAdmin = useIsAdmin();
  const queue = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: () =>
      runService.createPlan({
        datasetId: overview.datasetId,
        note: "Recompute communities from the graph page",
        steps: [{ stepType: GRAPH_ANALYTICS_STEP }],
      }),
  });
  const pending = overview.pendingRunStatus;
  const stale = overview.changesSince > 0;

  return (
    <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
      {overview.dateComputed && (
        <span>
          Computed{" "}
          {formatDistanceToNow(new Date(overview.dateComputed), {
            addSuffix: true,
          })}
        </span>
      )}
      {stale && !pending && (
        <span className="flex items-center gap-1 font-medium text-foreground">
          · {overview.changesSince.toLocaleString()}{" "}
          {overview.changesSince === 1 ? "change" : "changes"} since
          <InfoHint text="Relationships added or changed (new emails, merges, resolutions, groups) since communities were computed. Recompute to include them; saved groups stay together." />
        </span>
      )}
      {pending ? (
        <span className="flex items-center gap-1 text-primary">
          <Loader2 size={11} className="animate-spin" />
          {pending === "running" ? "Recomputing…" : "Recompute queued"}
          <InfoHint text="Queued for a `cipher worker` (CPU pool). Nothing runs until a worker is up; this page refreshes when it finishes." />
        </span>
      ) : isAdmin ? (
        <Button
          size="sm"
          variant={stale ? "default" : "outline"}
          onClick={() => queue.mutate()}
          disabled={queue.isPending}
          className={cn("h-7 gap-1.5 text-xs")}
        >
          <RefreshCw size={12} /> Recompute
        </Button>
      ) : (
        stale && <span>Ask an admin to recompute.</span>
      )}
    </span>
  );
}
