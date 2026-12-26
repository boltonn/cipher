"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { useDataset, useDatasetStats } from "@/features/datasets/api";
import { useRunPlanActions, useRunPlans } from "@/features/runs/hooks/use-run-plans";
import { STAGING } from "@/features/runs/types";
import { LIVE, WAITING, currentStepByType, stagingProgress } from "@/features/runs/utils";
import { ChooseAnalytics } from "@/features/start/components/choose-analytics";
import { ProcessingProgress } from "@/features/start/components/processing-progress";
import { StartSteps } from "@/features/start/components/start-steps";
import { useIsMenuHidden } from "@/features/start/hooks/use-start";
import { blockedSteps, isFindingPlan, latestSteps } from "@/features/start/utils";
import { PAGE_CONTAINER, PAGE_READING } from "@/lib/layout";
import { cn } from "@/lib/utils";
import { AlertTriangle, FolderInput, FolderSearch, Loader2 } from "lucide-react";
import Link from "next/link";
import { use } from "react";

const FINDING_LABELS: Record<string, string> = {
  archiveExtraction: "Unpacking any zip files…",
  textExtraction: "Reading text and counting scanned pages, for accurate times…",
};

/** A dataset on its way in: finding files, choosing analytics, then processing. Safe to leave and reopen. */
export default function StartDatasetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: dataset } = useDataset(id);
  const { data: plans, isError, refetch } = useRunPlans(id);
  const isMenuHidden = useIsMenuHidden();
  const { requeueRun } = useRunPlanActions();
  const staging = currentStepByType(plans).get(STAGING)?.step;
  const processing = plans?.find((plan) => !isFindingPlan(plan));
  const finding = latestSteps(plans?.find(isFindingPlan));
  const blocked = blockedSteps(finding);
  const current = finding.find(
    (step) => LIVE.includes(step.status) || (WAITING.includes(step.status) && !blocked.has(step.stepType))
  );
  const isFound = staging?.status === "completed" && !current;
  const { data: stats } = useDatasetStats(isFound ? id : undefined, {});
  const crawl = staging ? stagingProgress(staging) : null;

  return (
    <div className={cn(PAGE_CONTAINER, "pb-20 pt-6")}>
      <PageHeader eyebrow="Process files" value={dataset?.name} />
      <div className={cn(PAGE_READING, "space-y-6", isMenuHidden && "mx-auto")}>
        {isError ? (
          <PageError onRetry={() => refetch()} />
        ) : !plans ? (
          <PageLoading icon={FolderInput} label="Loading…" />
        ) : processing ? (
          <>
            <StartSteps step={4} />
            <ProcessingProgress datasetId={id} plan={processing} />
          </>
        ) : current ? (
          <>
            <StartSteps step={2} />
            <section className="flex flex-col items-center gap-3 rounded-2xl border border-border bg-muted/40 py-20">
              <Loader2 className="size-6 animate-spin text-primary" />
              <p className="text-sm text-foreground">
                {current.stepType !== STAGING
                  ? `Found ${(crawl?.found ?? 0).toLocaleString()} files. ${FINDING_LABELS[current.stepType] ?? "Reading them…"}`
                  : crawl?.found
                    ? `Listing files: ${crawl.found.toLocaleString()} so far`
                    : current.status === "queued"
                      ? "Starting…"
                      : "Listing the files in this folder…"}
              </p>
              <p className="text-xs text-muted-foreground">Your files are only read, never changed or moved.</p>
            </section>
          </>
        ) : !isFound ? (
          <EmptyState
            icon={AlertTriangle}
            title="Couldn't read the folder"
            body={staging?.errorMessage ?? "Check that the drive is still plugged in, then try again."}
            action={
              staging && (
                <Button onClick={() => requeueRun.mutate(staging.id)} disabled={requeueRun.isPending}>
                  Try again
                </Button>
              )
            }
          />
        ) : !stats ? (
          <PageLoading icon={FolderSearch} label="Counting files…" />
        ) : stats.totalFiles === 0 ? (
          <EmptyState
            icon={FolderSearch}
            title="No files in that folder"
            action={
              <Button asChild>
                <Link href="/start">Choose another folder</Link>
              </Button>
            }
          />
        ) : (
          <>
            <StartSteps step={3} />
            <p className="text-sm text-muted-foreground">
              Found <span className="font-medium text-foreground">{stats.totalFiles.toLocaleString()} files</span>.
              Choose what to look for, then press Go, or{" "}
              <Link href="/start" className="text-primary hover:underline">
                choose another folder
              </Link>
              .
            </p>
            <ChooseAnalytics datasetId={id} />
          </>
        )}
      </div>
    </div>
  );
}
