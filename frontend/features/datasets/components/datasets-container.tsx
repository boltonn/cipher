"use client";

import type { DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import { DatasetCard } from "@/features/datasets/components/dataset-card";
import { DatasetsTable } from "@/features/datasets/components/datasets-table";
import type { DatasetSummary } from "@/features/datasets/types";
import { Database, Loader2 } from "lucide-react";

export type DatasetsViewMode = "table" | "card";

interface DatasetsContainerProps {
  viewMode: DatasetsViewMode;
  datasets: DatasetSummary[];
  total: number;
  page: number;
  limit: number;
  /** Card columns that fit the page (from `useFitPage`). */
  columns: number;
  isLoading?: boolean;
  sortBy?: string;
  sortOrder?: DataTableSortOrder;
  filters: DataTableFilters;
  onPageChange: (page: number) => void;
  onSortChange: (sortBy: string, sortOrder: DataTableSortOrder) => void;
  onFilterChange: (key: string, value: DataTableFilters[string]) => void;
}

export function DatasetsContainer({
  viewMode,
  datasets,
  total,
  page,
  limit,
  columns,
  isLoading,
  sortBy,
  sortOrder,
  filters,
  onPageChange,
  onSortChange,
  onFilterChange,
}: DatasetsContainerProps) {
  if (isLoading) {
    return (
      <div className="flex items-center justify-center gap-2 text-muted-foreground py-16">
        <Loader2 className="h-4 w-4 animate-spin text-primary" />
        <span className="text-xs">Searching datasets…</span>
      </div>
    );
  }

  if (viewMode === "table") {
    return (
      <DatasetsTable
        datasets={datasets}
        total={total}
        page={page}
        limit={limit}
        sortBy={sortBy}
        sortOrder={sortOrder}
        filters={filters}
        onPageChange={onPageChange}
        onSortChange={onSortChange}
        onFilterChange={onFilterChange}
      />
    );
  }

  if (datasets.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-32 text-muted-foreground">
        <Database className="h-12 w-12 text-muted-foreground mb-4" />
        <p className="text-xs text-muted-foreground">No datasets found</p>
      </div>
    );
  }

  return (
    <div className="grid gap-4" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
      {datasets.map((dataset) => (
        <DatasetCard key={dataset.id} dataset={dataset} />
      ))}
    </div>
  );
}
