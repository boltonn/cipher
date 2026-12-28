"use client";

import { PageHeader } from "@/components/page-header";
import { PageLoading } from "@/components/page-loading";
import { useDataset } from "@/features/datasets/api";
import { DatasetBreadcrumb } from "@/features/datasets/components/dataset-breadcrumb";
import { EnrichmentPipeline } from "@/features/datasets/components/enrichment-pipeline";
import { PAGE_CONTAINER } from "@/lib/layout";
import { cn } from "@/lib/utils";
import { Cpu } from "lucide-react";
import Link from "next/link";

/** Everything that runs on a dataset: each analytic's progress, estimates, runs and errors. */
export function DatasetPipeline({ datasetId }: { datasetId: string }) {
  const { data: dataset, isPending } = useDataset(datasetId);
  if (isPending) return <PageLoading icon={Cpu} label="Loading analytics…" />;
  return (
    <div className={cn(PAGE_CONTAINER, "pt-5 pb-20")}>
      <PageHeader>
        <DatasetBreadcrumb dataset={dataset} title="Analytics" />
      </PageHeader>
      <div className="mt-4 mb-6">
        <div className="flex items-center gap-2.5">
          <Cpu size={16} className="text-primary" />
          <h1 className="text-xl font-bold text-foreground">Analytics</h1>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          What has run on{" "}
          <Link href={`/datasets/${datasetId}`} className="text-foreground hover:text-primary hover:underline">
            {dataset?.name ?? "this dataset"}
          </Link>
          , what is running now, and what is left to run.
        </p>
      </div>
      <EnrichmentPipeline datasetId={datasetId} />
    </div>
  );
}
