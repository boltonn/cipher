"use client";

import { PageLoading } from "@/components/page-loading";
import { DatasetPipeline } from "@/features/datasets/components/dataset-pipeline";
import { DatasetAnalytics } from "@/features/start/components/dataset-analytics";
import { useIsLaptop } from "@/features/start/hooks/use-start";
import { Cpu } from "lucide-react";
import { use } from "react";

/** A dataset's analytics. On a laptop they are chosen and followed here; elsewhere it shows every run and request. */
export default function DatasetAnalyticsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const isLaptop = useIsLaptop();
  if (isLaptop === undefined) return <PageLoading icon={Cpu} label="Loading analytics…" />;
  return isLaptop ? <DatasetAnalytics datasetId={id} /> : <DatasetPipeline datasetId={id} />;
}
