"use client";

import { useDatasetStats } from "@/features/datasets/api";
import { DatasetStat } from "@/features/datasets/components/dataset-card";
import type { DatasetSummary } from "@/features/datasets/types";
import type { RunPlan } from "@/features/runs/types";
import { AnalyticsCount, StatusText, TimeLeft } from "@/features/start/components/dataset-status";
import { FiletypeCounts } from "@/features/start/components/file-counts";
import { RunControl } from "@/features/start/components/run-control";
import { RunningNow } from "@/features/start/components/running-now";
import { useStartView } from "@/features/start/store";
import { analyticCount, datasetHref, datasetState, fileCount, isReady } from "@/features/start/utils";
import { cn, formatBytes, formatCompactNumber } from "@/lib/utils";
import { format, parseISO } from "date-fns";
import { CalendarClock, Cpu, Files, HardDrive } from "lucide-react";
import Link from "next/link";

export interface DatasetRow {
  dataset: DatasetSummary;
  plans: RunPlan[];
}

const CARD_LOOK =
  "group relative flex flex-col rounded-xl border bg-muted/40 p-5 transition-colors hover:border-primary/40 hover:bg-muted/60";

/** The dataset's name, which opens it wherever its card is clicked. */
function NameLink({ dataset, plans }: DatasetRow) {
  const setAddingTo = useStartView((state) => state.setAddingTo);
  return (
    <Link
      href={datasetHref(dataset.id, plans)}
      onClick={() => setAddingTo(isReady(plans) ? dataset.id : null)}
      className="block truncate text-sm font-semibold text-foreground transition-colors outline-none group-hover:text-primary after:absolute after:inset-0 after:rounded-xl focus-visible:after:ring-2 focus-visible:after:ring-ring"
    >
      {dataset.name}
    </Link>
  );
}

/** A dataset being processed, across the page: each analytic running on it with its own bar, and the time left. */
export function LiveDatasetCard({ dataset, plans }: DatasetRow) {
  const { current, done, total } = datasetState(plans);
  return (
    <li className={cn(CARD_LOOK, "gap-5 border-primary/25")}>
      <div className="flex items-center gap-4">
        <RunControl datasetId={dataset.id} plans={plans} />
        <div className="min-w-0 flex-1">
          <NameLink dataset={dataset} plans={plans} />
          <p className="mt-0.5 truncate text-xs text-muted-foreground tabular-nums">
            {[
              total > 0 && `${done} of ${analyticCount(total, total)} done`,
              dataset.fileCount > 0 && fileCount(dataset.fileCount),
              dataset.totalSizeBytes > 0 && formatBytes(dataset.totalSizeBytes),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <p className="shrink-0 text-right">
          <TimeLeft datasetId={dataset.id} plans={plans} />
        </p>
      </div>
      <RunningNow datasetId={dataset.id} steps={current} />
    </li>
  );
}

/** Any other dataset: how it ended or what it waits for, what is in it, and its numbers. */
export function DatasetStatusCard({ dataset, plans }: DatasetRow) {
  const { data: stats } = useDatasetStats(dataset.id, {}, { quiet: true, stepsDone: datasetState(plans).stepsDone });
  return (
    <li className={cn(CARD_LOOK, "border-border/50")}>
      <div className="flex items-center gap-3">
        <RunControl datasetId={dataset.id} plans={plans} />
        <div className="min-w-0 flex-1">
          <NameLink dataset={dataset} plans={plans} />
          <StatusText plans={plans} className="mt-0.5" />
        </div>
      </div>
      <FiletypeCounts items={stats?.byFiletypeGroup ?? []} className="mt-4" />
      <div className="mt-4 grid grid-cols-[1.35fr_1fr_1.1fr_auto] gap-2 border-t border-border/50 pt-3">
        {plans.length > 0 && (
          <DatasetStat
            icon={<Cpu size={11} />}
            label="Analytics"
            value={<AnalyticsCount datasetId={dataset.id} plans={plans} />}
          />
        )}
        <DatasetStat icon={<Files size={11} />} label="Files" value={formatCompactNumber(dataset.fileCount)} />
        <DatasetStat icon={<HardDrive size={11} />} label="Size" value={formatBytes(dataset.totalSizeBytes)} />
        <DatasetStat
          icon={<CalendarClock size={11} />}
          label="Updated"
          value={format(parseISO(dataset.dateLastUpdated), "MMM d")}
        />
      </div>
    </li>
  );
}
