"use client";

import type { DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import { ViewToggle, type ListView } from "@/components/view-toggle";
import { PageHeader } from "@/components/page-header";
import { PagedFooter } from "@/components/page-footer-bar";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { NewDatasetButton } from "@/features/datasets/components/dataset-admin-actions";
import { DatasetRequestForm } from "@/features/datasets/components/dataset-create-form";
import { NewDeckButton } from "@/features/datasets/components/new-deck-button";
import { DatasetsContainer } from "@/features/datasets/components/datasets-container";
import { DatasetsSearchBar } from "@/features/datasets/components/datasets-search-bar";
import type { DatasetRequest } from "@/features/datasets/types";
import { ProcessFolderButton } from "@/features/start/components/process-folder-button";
import { useDatasetsWithRuns, useIsLaptop } from "@/features/start/hooks/use-start";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { Database, Plus } from "lucide-react";
import { useState } from "react";

/** Maps the DataTable's generic per-column filters onto the backend's DatasetRequest shape. */
function toDatasetRequest(filters: DataTableFilters): Partial<DatasetRequest> {
  const name = filters.name as string | undefined;
  const dateCreated = filters.dateCreated as { from?: string; to?: string } | undefined;
  const dateLastUpdated = filters.dateLastUpdated as { from?: string; to?: string } | undefined;

  return {
    query: name || undefined,
    dateCreatedFrom: dateCreated?.from,
    dateCreatedTo: dateCreated?.to,
    dateLastUpdatedFrom: dateLastUpdated?.from,
    dateLastUpdatedTo: dateLastUpdated?.to,
  };
}

const BY_NAME = { sortBy: "name", sortOrder: "asc" } as const;
const LAST_WORKED_ON = { sortBy: "dateLastUpdated", sortOrder: "desc" } as const;

/** Row and card heights, to fill the window with whole rows; a table also has a toolbar and a header. */
const FIT = {
  table: { itemHeight: 44, reserved: 77 },
  grid: { minItemWidth: 300, itemHeight: 214, gap: 16 },
};
/** The same with a status on every dataset. */
const FIT_WITH_STATUS = {
  table: { itemHeight: 60, reserved: 40 },
  grid: { minItemWidth: 330, itemHeight: 186, gap: 16 },
};

/** Datasets you ask an admin for, where files are loaded by someone else. */
function RequestDatasetButton() {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="h-9 border-border bg-muted/40 text-muted-foreground hover:border-primary/40 hover:bg-primary/10 hover:text-primary"
        >
          <Plus size={14} className="mr-1.5" />
          Request Dataset
        </Button>
      </DialogTrigger>
      <DialogContent
        className="border-border bg-transparent p-0 ring-0 sm:max-w-2xl"
        onInteractOutside={(event) => event.preventDefault()}
        onEscapeKeyDown={(event) => event.preventDefault()}
      >
        <DialogTitle className="sr-only">Request Dataset</DialogTitle>
        <DatasetRequestForm onClose={() => setIsOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

/** Every dataset, as cards or a table. On a laptop, which processes them itself, each with its status. */
export default function DatasetsPage() {
  const isLaptop = useIsLaptop();
  const [viewMode, setViewMode] = useLocalStorageState<ListView>("datasets:view", "grid");
  const [fitRef, fit] = useFitPage((isLaptop ? FIT_WITH_STATUS : FIT)[viewMode]);
  const [page, setPage] = usePageNumber(fit.pageSize);
  const limit = fit.pageSize ?? 0;
  const [sort, setSort] = useState<{ sortBy: string; sortOrder: DataTableSortOrder }>();
  const [filters, setFilters] = useState<DataTableFilters>({});
  const { sortBy, sortOrder } = sort ?? (isLaptop ? LAST_WORKED_ON : BY_NAME);

  const { datasets, total, plans, isPending, isFetching } = useDatasetsWithRuns(
    {
      ...toDatasetRequest(filters),
      sortBy: sortBy as DatasetRequest["sortBy"],
      sortOrder,
      limit,
      page,
    },
    { enabled: isLaptop !== undefined && fit.pageSize !== undefined }
  );

  const handleSortChange = (field: string, order: DataTableSortOrder) => {
    setSort({ sortBy: field, sortOrder: order });
    setPage(1);
  };

  const handleFilterChange = (key: string, value: DataTableFilters[string]) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  };

  const clearAllFilters = () => {
    setFilters({});
    setPage(1);
  };

  return (
    <div className="flex h-full flex-col">
      <div className="relative mx-auto flex min-h-0 w-full max-w-400 flex-1 flex-col px-6 pt-5">
        <PageHeader
          eyebrow="Datasets"
          icon={<Database size={10} className="text-primary/50" />}
          value={`${total.toLocaleString()} ${total === 1 ? "dataset" : "datasets"}`}
          actions={
            <>
              <ViewToggle value={viewMode} onChange={setViewMode} />
              {isLaptop ? (
                <>
                  <NewDeckButton />
                  <ProcessFolderButton />
                </>
              ) : (
                <>
                  <NewDatasetButton />
                  <NewDeckButton />
                  <RequestDatasetButton />
                </>
              )}
            </>
          }
        />

        <div className="mt-4">
          <DatasetsSearchBar
            query={filters.name as string | undefined}
            onSearch={(query) => handleFilterChange("name", query || undefined)}
            onClearFilters={clearAllFilters}
            isSearching={isFetching && isPending}
          />
        </div>

        <div ref={fitRef} data-page-scroll className="relative z-10 mt-4 mb-6 min-h-0 flex-1 overflow-y-auto">
          <DatasetsContainer
            viewMode={viewMode}
            datasets={datasets}
            plans={plans}
            total={total}
            page={page}
            limit={limit}
            columns={fit.columns}
            isLoading={isPending || !fit.pageSize}
            sortBy={sortBy}
            sortOrder={sortOrder}
            filters={filters}
            onPageChange={setPage}
            onSortChange={handleSortChange}
            onFilterChange={handleFilterChange}
          />
        </div>
      </div>

      <PagedFooter
        currentPage={page}
        totalItems={total}
        itemsPerPage={fit.pageSize}
        onPageChange={setPage}
        isLoading={isFetching && isPending}
      />
    </div>
  );
}
