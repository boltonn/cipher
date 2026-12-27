"use client";

import { DataTable } from "@/components/data-table/data-table";
import type { DataTableColumn, DataTableSortOrder } from "@/components/data-table/types";
import { AnalyticsCount, StatusText, TimeLeft } from "@/features/start/components/dataset-status";
import type { DatasetRow } from "@/features/start/components/dataset-status-card";
import { RunControl } from "@/features/start/components/run-control";
import { RunningNow } from "@/features/start/components/running-now";
import { useStartView } from "@/features/start/store";
import { datasetHref, datasetState, isReady } from "@/features/start/utils";
import { formatBytes, formatCompactNumber } from "@/lib/utils";
import { format, parseISO } from "date-fns";
import { Layers } from "lucide-react";
import { useRouter } from "next/navigation";

const ROW_HEIGHT_PX = 60;

/** A cell with controls of its own: a click on them doesn't open the row. */
const Controls = ({ children }: { children: React.ReactNode }) => (
  <span onClick={(event) => event.stopPropagation()}>{children}</span>
);

const columns: DataTableColumn<DatasetRow>[] = [
  {
    key: "name",
    header: "Name",
    type: "text",
    sortable: true,
    width: "minmax(12rem,1.6fr)",
    render: ({ dataset, plans }) => (
      <span className="flex items-center gap-3">
        {dataset.kind === "deck" ? (
          <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
            <Layers className="size-3.5" />
          </span>
        ) : (
          <Controls>
            <RunControl datasetId={dataset.id} plans={plans} size="sm" />
          </Controls>
        )}
        <span className="truncate font-medium">{dataset.name}</span>
      </span>
    ),
  },
  {
    key: "status",
    header: "Status",
    type: "text",
    width: "minmax(12rem,2fr)",
    render: ({ dataset, plans }) => {
      const { isLive, current } = datasetState(plans);
      if (dataset.kind === "deck") return <span className="text-muted-foreground">Deck</span>;
      return isLive ? (
        <RunningNow datasetId={dataset.id} steps={current.slice(0, 1)} isCompact className="pr-4" />
      ) : (
        <StatusText plans={plans} className="text-sm" />
      );
    },
  },
  {
    key: "timeLeft",
    header: "Time left",
    type: "text",
    width: "minmax(9.5rem,1fr)",
    render: ({ dataset, plans }) => datasetState(plans).isRunning && <TimeLeft datasetId={dataset.id} plans={plans} />,
  },
  {
    key: "analytics",
    header: "Analytics",
    type: "text",
    width: "6rem",
    render: ({ dataset, plans }) =>
      plans.length > 0 && (
        <Controls>
          <AnalyticsCount datasetId={dataset.id} plans={plans} />
        </Controls>
      ),
  },
  {
    key: "fileCount",
    header: "Files",
    type: "number",
    sortable: true,
    align: "right",
    width: "4.5rem",
    render: ({ dataset }) => dataset.kind === "files" && formatCompactNumber(dataset.fileCount),
  },
  {
    key: "totalSizeBytes",
    header: "Size",
    type: "number",
    sortable: true,
    align: "right",
    width: "5.25rem",
    render: ({ dataset }) => dataset.kind === "files" && formatBytes(dataset.totalSizeBytes),
  },
  {
    key: "dateLastUpdated",
    header: "Updated",
    type: "date",
    sortable: true,
    align: "right",
    width: "7rem",
    render: ({ dataset }) => format(parseISO(dataset.dateLastUpdated), "MMM d, yyyy"),
  },
];

/** The same datasets as rows: what runs now with its own bar, where the others say how they ended. */
export function DatasetStatusTable({
  rows,
  total,
  sortBy,
  sortOrder,
  onSortChange,
}: {
  rows: DatasetRow[];
  total: number;
  sortBy?: string;
  sortOrder?: DataTableSortOrder;
  onSortChange: (sortBy: string, sortOrder: DataTableSortOrder) => void;
}) {
  const router = useRouter();
  const setAddingTo = useStartView((state) => state.setAddingTo);
  return (
    <DataTable
      columns={columns}
      data={rows}
      getRowId={({ dataset }) => dataset.id}
      total={total}
      page={1}
      limit={rows.length}
      sortBy={sortBy}
      sortOrder={sortOrder}
      filters={{}}
      rowHeight={ROW_HEIGHT_PX}
      maxBodyHeight={null}
      showPagination={false}
      onPageChange={() => undefined}
      onFilterChange={() => undefined}
      onSortChange={onSortChange}
      onRowClick={({ dataset, plans }) => {
        setAddingTo(isReady(plans) ? dataset.id : null);
        router.push(datasetHref(dataset.id, plans));
      }}
    />
  );
}
