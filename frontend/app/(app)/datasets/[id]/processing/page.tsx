"use client";

import { PageHeader } from "@/components/page-header";
import { PageLoading } from "@/components/page-loading";
import { useDataset } from "@/features/datasets/api";
import { EnrichmentPipeline } from "@/features/datasets/components/enrichment-pipeline";
import { PAGE_CONTAINER } from "@/lib/layout";
import { cn } from "@/lib/utils";
import { ChevronRight, Cpu } from "lucide-react";
import Link from "next/link";
import { use } from "react";

/** Everything that runs on a dataset: each analytic's progress, estimates, runs and errors. */
export default function DatasetProcessingPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: dataset, isPending } = useDataset(id);
  if (isPending) return <PageLoading icon={Cpu} label="Loading processing…" />;
  const name = dataset?.name ?? "Dataset";
  return (
    <div className={cn(PAGE_CONTAINER, "pb-20 pt-5")}>
      <PageHeader>
        <div className="flex flex-col">
          <span className="flex items-center gap-1 text-xs font-medium text-muted-foreground">
            <Link href="/datasets" className="transition-colors hover:text-primary">
              Registry
            </Link>
            <ChevronRight size={12} />
            <Link href={`/datasets/${id}`} className="transition-colors hover:text-primary">
              {name}
            </Link>
          </span>
          <span className="text-xs font-mono text-primary/80">Processing</span>
        </div>
      </PageHeader>

      <div className="mb-6 mt-4">
        <div className="flex items-center gap-2.5">
          <Cpu size={16} className="text-primary" />
          <h1 className="text-xl font-bold text-foreground">Processing</h1>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          What has run on{" "}
          <Link href={`/datasets/${id}`} className="text-foreground hover:text-primary hover:underline">
            {name}
          </Link>
          , what is running now, and what is left to run.
        </p>
      </div>

      <EnrichmentPipeline datasetId={id} />
    </div>
  );
}
