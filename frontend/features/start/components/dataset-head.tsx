"use client";

import { Button } from "@/components/ui/button";
import type { DatasetStatsResponse } from "@/features/datasets/types";
import type { RunPlan } from "@/features/runs/types";
import { AnalyticsCount, STATUS_LABEL, TimeLeft } from "@/features/start/components/dataset-status";
import { RunControl } from "@/features/start/components/run-control";
import { RunningNow } from "@/features/start/components/running-now";
import { CARD } from "@/features/start/components/start-page";
import { datasetState, errorLine, fileCount, stepLabel, timeSpent, timeText } from "@/features/start/utils";
import { cn, formatBytes } from "@/lib/utils";
import { ArrowRight, RotateCw } from "lucide-react";
import Link from "next/link";

/** What a dataset's page opens with: its round button and files, and what is happening to them. */
export function DatasetHead({
  datasetId,
  name,
  stats,
  plans,
}: {
  datasetId: string;
  name: string;
  stats: DatasetStatsResponse;
  plans: RunPlan[];
}) {
  const { status, isRunning, isLive, steps, current, failed, done } = datasetState(plans);
  const took = timeSpent(steps);
  const hasEnded = !isRunning;

  return (
    <section aria-label={name} className={cn(CARD, "p-6")}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-4">
        <RunControl datasetId={datasetId} plans={plans} size="lg" />
        <div className="min-w-64 flex-1">
          <h1 className="truncate text-xl font-bold text-foreground">{name}</h1>
          <p className="mt-1 text-sm text-muted-foreground tabular-nums">
            {fileCount(stats.totalFiles)}
            {!!stats.totalSizeBytes && ` · ${formatBytes(stats.totalSizeBytes)}`}
          </p>
        </div>
        {isLive && (
          <p className="text-right">
            <TimeLeft datasetId={datasetId} plans={plans} isLarge />
          </p>
        )}
        {(hasEnded || status === "waiting") && (
          <div className="flex items-center gap-6">
            <div className="text-right">
              <p className="text-2xl leading-8 font-semibold tracking-tight text-foreground">{STATUS_LABEL[status]}</p>
              <p className="text-xs text-muted-foreground tabular-nums">
                {hasEnded ? (
                  <>
                    <AnalyticsCount datasetId={datasetId} plans={plans} withNoun />
                    {took > 0 &&
                      (status === "paused"
                        ? ` · ${timeText(took).toLowerCase()} so far`
                        : ` · took ${timeText(took).toLowerCase()}`)}
                  </>
                ) : (
                  "Begins as soon as this computer is free"
                )}
              </p>
            </div>
            {hasEnded && done > 0 && (
              <Button asChild className="h-10 px-4">
                <Link href={`/datasets/${datasetId}`}>
                  Open the results <ArrowRight />
                </Link>
              </Button>
            )}
          </div>
        )}
      </div>

      {isLive && (
        <>
          <RunningNow datasetId={datasetId} steps={current} className="mt-6" />
          <div className="mt-5 flex flex-wrap items-center justify-between gap-x-6 gap-y-1 border-t border-border/60 pt-4 text-xs text-muted-foreground tabular-nums">
            <p>
              <AnalyticsCount datasetId={datasetId} plans={plans} withNoun />. Keep the laptop plugged in and the drive
              connected.
            </p>
            {done > 0 && (
              <Link
                href={`/datasets/${datasetId}`}
                className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
              >
                See the results so far <ArrowRight size={12} />
              </Link>
            )}
          </div>
        </>
      )}

      {hasEnded && failed.length > 0 && (
        <ul className="mt-5 divide-y divide-destructive/15 rounded-xl border border-destructive/25 bg-destructive/[0.06]">
          <li className="flex items-center gap-1.5 px-4 py-2.5 text-xs text-muted-foreground">
            Press <RotateCw className="size-3 text-destructive" aria-label="the round arrow" /> to run these again.
            Everything else is kept.
          </li>
          {failed.map((step) => (
            <li key={step.id} className="px-4 py-3">
              <p className="text-sm font-medium text-foreground">{stepLabel(step.stepType)} failed</p>
              {step.errorMessage && (
                <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed break-words text-muted-foreground">
                  {errorLine(step.errorMessage)}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
