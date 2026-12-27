"use client";

import type { DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import type { ListView } from "@/components/view-toggle";
import { DatasetCard } from "@/features/datasets/components/dataset-card";
import { DatasetsTable } from "@/features/datasets/components/datasets-table";
import type { DatasetSummary } from "@/features/datasets/types";
import type { RunPlan } from "@/features/runs/types";
import { DatasetStatusCard, LiveDatasetCard } from "@/features/start/components/dataset-status-card";
import { DatasetStatusTable } from "@/features/start/components/dataset-status-table";
import { datasetState } from "@/features/start/utils";
import { Database, Loader2 } from "lucide-react";

interface DatasetsContainerProps {
  viewMode: ListView;
  datasets: DatasetSummary[];
  /** On a laptop, the runs each dataset's status comes from, by dataset. */
  plans?: ReadonlyMap<string, RunPlan[]>;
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
  plans,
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

  const rows = datasets.map((dataset) => ({ dataset, plans: plans?.get(dataset.id) ?? [] }));
  const live = rows.filter((row) => datasetState(row.plans).isLive);
  const others = rows.filter((row) => !live.includes(row));

  if (viewMode === "table") {
    return plans && datasets.length ? (
      <DatasetStatusTable
        rows={[...live, ...others]}
        total={total}
        sortBy={sortBy}
        sortOrder={sortOrder}
        onSortChange={onSortChange}
      />
    ) : (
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
    <div className="@container space-y-6">
      {live.length > 0 && (
        <ul aria-label="In progress" className="space-y-4">
          {live.map((row) => (
            <LiveDatasetCard key={row.dataset.id} {...row} />
          ))}
        </ul>
      )}
      <ul className="grid gap-4" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
        {others.map((row) =>
          plans?.has(row.dataset.id) ? (
            <DatasetStatusCard key={row.dataset.id} {...row} />
          ) : (
            <li key={row.dataset.id}>
              <DatasetCard dataset={row.dataset} />
            </li>
          )
        )}
      </ul>
    </div>
  );
}
