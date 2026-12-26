"use client";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { PageError } from "@/components/page-loading";
import { useEnrichmentConfig, useEnrichmentEstimates } from "@/features/datasets/api";
import { EstimateBadge } from "@/features/datasets/components/estimate-badge";
import { metaFor } from "@/features/datasets/enrichment-steps";
import { ANALYTICS, hasWork, sumEstimates } from "@/features/datasets/request-types";
import { useRunPlanActions } from "@/features/runs/hooks/use-run-plans";
import { stepsToQueue, tickedAtFirst, toggleAnalytic } from "@/features/start/utils";
import { Loader2, Play } from "lucide-react";
import { useState } from "react";

const DESCRIPTIONS = new Map<string, string>([
  ...ANALYTICS.map((analytic) => [analytic.type, analytic.description] as const),
  ["faceMatching", "Propose who each face is, from the people you already know."],
  ["identityDocument", "Read passports, licenses and ID cards, and suggest who they belong to."],
]);

/** What can run on the files that were found, with the time each takes here. Whatever is timed starts ticked. */
export function ChooseAnalytics({ datasetId }: { datasetId: string }) {
  const estimatesQuery = useEnrichmentEstimates(datasetId);
  const configQuery = useEnrichmentConfig();
  const { create } = useRunPlanActions();
  const [picked, setPicked] = useState<ReadonlySet<string> | null>(null);

  if (estimatesQuery.isError || configQuery.isError) {
    return (
      <PageError
        onRetry={() => {
          estimatesQuery.refetch();
          configQuery.refetch();
        }}
      />
    );
  }
  if (estimatesQuery.isPending || configQuery.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Working out times…
      </p>
    );
  }

  const offered = estimatesQuery.data.items.filter((estimate) => hasWork(estimate) && estimate.progress < 1);
  const offeredTypes = new Set(offered.map((estimate) => estimate.enrichmentType));
  const chosen = picked ?? tickedAtFirst(offered, configQuery.data.dependencies);
  const selected = offered.filter((estimate) => chosen.has(estimate.enrichmentType));
  const go = () =>
    create.mutate({
      datasetId,
      note: "Guided start",
      steps: stepsToQueue(selected.map((estimate) => estimate.enrichmentType)),
    });

  return (
    <section className="rounded-2xl border border-border bg-muted/40">
      <div className="flex items-center justify-between border-b border-border px-5 py-3">
        <h2 className="text-sm font-medium text-foreground">What should run?</h2>
        <div className="flex gap-1">
          <Button variant="ghost" size="sm" onClick={() => setPicked(new Set(offeredTypes))}>
            All
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setPicked(new Set())}>
            None
          </Button>
        </div>
      </div>
      <ul className="divide-y divide-border/60">
        {offered.map((estimate) => {
          const meta = metaFor(estimate.enrichmentType);
          return (
            <li key={estimate.enrichmentType}>
              <label className="flex items-start gap-3 px-5 py-3 hover:bg-primary/5">
                <Checkbox
                  className="mt-0.5"
                  checked={chosen.has(estimate.enrichmentType)}
                  onCheckedChange={() =>
                    setPicked(
                      toggleAnalytic({
                        chosen,
                        type: estimate.enrichmentType,
                        offered: offeredTypes,
                        dependencies: configQuery.data.dependencies,
                      })
                    )
                  }
                />
                <meta.Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm text-foreground">{meta.label}</span>
                  <span className="line-clamp-2 text-xs text-muted-foreground">
                    {DESCRIPTIONS.get(estimate.enrichmentType)}
                  </span>
                  {estimate.eligible.estimable && estimate.eligible.note && (
                    <span className="block text-xs text-annotation">{estimate.eligible.note}</span>
                  )}
                </span>
                <EstimateBadge estimate={estimate} className="mt-0.5 shrink-0" />
              </label>
            </li>
          );
        })}
      </ul>
      <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-4 rounded-b-2xl border-t border-border bg-card px-5 py-4">
        <div>
          <p className="text-sm text-annotation">
            {selected.length ? (
              <>
                Estimated time: <span className="font-medium tabular-nums">{sumEstimates(selected)}</span>
              </>
            ) : (
              "Nothing chosen"
            )}
          </p>
          <p className="text-xs text-muted-foreground">
            Based on measured speeds and the files found. With a range, the longer time is if every file that might need
            work does. It updates as the work runs.
          </p>
        </div>
        <Button size="lg" onClick={go} disabled={selected.length === 0 || create.isPending}>
          {create.isPending ? <Loader2 className="animate-spin" /> : <Play />}
          Go
        </Button>
      </div>
    </section>
  );
}
