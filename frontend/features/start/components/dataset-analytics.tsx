"use client";

import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { useDataset, useDatasetStats } from "@/features/datasets/api";
import { DatasetBreadcrumb } from "@/features/datasets/components/dataset-breadcrumb";
import { useRunPlans } from "@/features/runs/hooks/use-run-plans";
import { ChooseAnalytics } from "@/features/start/components/choose-analytics";
import { DatasetHead } from "@/features/start/components/dataset-head";
import { ProcessingProgress } from "@/features/start/components/processing-progress";
import { StagingProgress } from "@/features/start/components/stage-files";
import { StartPage } from "@/features/start/components/start-page";
import { useChoices, useStartView } from "@/features/start/store";
import { datasetState, isStagingPlan, NO_CHOICES, STAGING_STEPS } from "@/features/start/utils";
import { FolderInput } from "lucide-react";

/** A dataset on its way in: its files being staged, then its analytics to choose, then to follow. Safe to leave. */
export function DatasetAnalytics({ datasetId: id }: { datasetId: string }) {
  const { data: dataset } = useDataset(id);
  const { data: plans, isError, refetch } = useRunPlans(id);
  const { status, isRunning, stepsDone } = datasetState(plans);
  const { data: stats } = useDatasetStats(plans && id, {}, { isLive: status === "staging", stepsDone });
  const { addingTo, setAddingTo } = useStartView();
  const [choices, setChoices] = useChoices(id);
  const header = (
    <PageHeader>
      <DatasetBreadcrumb dataset={dataset} title="Analytics" />
    </PageHeader>
  );

  if (isError || !plans || !stats || !dataset) {
    return (
      <StartPage>
        {header}
        {isError ? (
          <PageError onRetry={() => refetch()} />
        ) : (
          <PageLoading icon={FolderInput} label="Loading…" className="py-32" />
        )}
      </StartPage>
    );
  }

  const stagingPlan = plans.find(isStagingPlan);
  const isStaged =
    stats.totalFiles > 0 &&
    !stagingPlan?.steps.some((step) => STAGING_STEPS.has(step.stepType) && step.status !== "completed");
  const analyzed = plans.find((plan) => plan.steps.some((step) => !STAGING_STEPS.has(step.stepType)));
  const stopChoosing = () => {
    setChoices(NO_CHOICES);
    setAddingTo(null);
  };

  if (isStaged && !isRunning && addingTo === id) {
    return (
      <ChooseAnalytics
        dataset={dataset}
        stats={stats}
        completed={
          new Set(
            plans.flatMap((plan) =>
              plan.steps.filter((step) => step.status === "completed").map((step) => step.stepType)
            )
          )
        }
        lastFiles={analyzed?.filetypeSelection ?? null}
        choices={choices}
        onChoices={setChoices}
        onStarted={stopChoosing}
        onCancel={analyzed && stopChoosing}
      />
    );
  }
  if (!analyzed) return <StagingProgress dataset={dataset} stats={stats} plan={stagingPlan} />;
  return (
    <StartPage>
      {header}
      <DatasetHead datasetId={id} name={dataset.name} stats={stats} plans={plans} />
      <ProcessingProgress datasetId={id} plans={plans} />
    </StartPage>
  );
}
