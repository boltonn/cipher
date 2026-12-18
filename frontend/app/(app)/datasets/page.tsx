"use client";

import type { DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import { PageHeader } from "@/components/page-header";
import { PagedFooter } from "@/components/page-footer-bar";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useDatasetsList } from "@/features/datasets/api";
import { NewDatasetButton } from "@/features/datasets/components/dataset-admin-actions";
import { DatasetRequestForm } from "@/features/datasets/components/dataset-create-form";
import { NewDeckButton } from "@/features/datasets/components/new-deck-button";
import { DatasetsContainer, type DatasetsViewMode } from "@/features/datasets/components/datasets-container";
import { DatasetsSearchBar } from "@/features/datasets/components/datasets-search-bar";
import type { DatasetRequest } from "@/features/datasets/types";
import { cn } from "@/lib/utils";
import { Database, LayoutGrid, Plus, Table2 } from "lucide-react";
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

export default function DatasetSearchPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const [viewMode, setViewMode] = useState<DatasetsViewMode>("card");
  // table: 44px rows under a 77px toolbar + header; cards: 214px tall
  const [fitRef, fit] = useFitPage(
    viewMode === "table" ? { itemHeight: 44, reserved: 77 } : { minItemWidth: 300, itemHeight: 214, gap: 16 }
  );
  const [page, setPage] = usePageNumber(fit.pageSize);
  const limit = fit.pageSize ?? 0;
  const [sortBy, setSortBy] = useState<string>("name");
  const [sortOrder, setSortOrder] = useState<DataTableSortOrder>("asc");
  const [filters, setFilters] = useState<DataTableFilters>({});

  const { data, isLoading, isFetching } = useDatasetsList(
    {
      ...toDatasetRequest(filters),
      sortBy: sortBy as DatasetRequest["sortBy"],
      sortOrder,
      limit,
      page,
    },
    fit.pageSize !== undefined
  );

  const datasets = data?.data ?? [];
  const total = data?.total ?? 0;

  const handleSortChange = (field: string, order: DataTableSortOrder) => {
    setSortBy(field);
    setSortOrder(order);
    setPage(1);
  };

  const handleFilterChange = (key: string, value: DataTableFilters[string]) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  };

  const handleSearch = (query: string) => {
    handleFilterChange("name", query || undefined);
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
              <ButtonGroup>
                {(
                  [
                    { mode: "card", label: "Card view", Icon: LayoutGrid },
                    { mode: "table", label: "Table view", Icon: Table2 },
                  ] as const
                ).map(({ mode, label, Icon }) => (
                  <Button
                    key={mode}
                    variant="outline"
                    size="icon"
                    onClick={() => setViewMode(mode)}
                    aria-label={label}
                    aria-pressed={viewMode === mode}
                    className={cn(
                      "h-9 w-9 border-border bg-muted/40",
                      viewMode === mode
                        ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    <Icon size={14} />
                  </Button>
                ))}
              </ButtonGroup>

              <NewDatasetButton />
              <NewDeckButton />

              <Dialog open={createOpen} onOpenChange={setCreateOpen}>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-9 bg-muted/40 border-border text-muted-foreground hover:border-primary/40 hover:bg-primary/10 hover:text-primary"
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
                  <DatasetRequestForm onClose={() => setCreateOpen(false)} />
                </DialogContent>
              </Dialog>
            </>
          }
        />

        {/* 2. Search bar */}
        <div className="mt-4">
          <DatasetsSearchBar
            query={filters.name as string | undefined}
            onSearch={handleSearch}
            onClearFilters={clearAllFilters}
            isSearching={isFetching}
          />
        </div>

        {/* 3. Content Area */}
        <div ref={fitRef} className="relative z-10 mt-4 mb-6 min-h-0 flex-1 overflow-y-auto">
          <DatasetsContainer
            viewMode={viewMode}
            datasets={datasets}
            total={total}
            page={page}
            limit={limit}
            columns={fit.columns}
            isLoading={isLoading || !fit.pageSize}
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
        isLoading={isFetching}
      />
    </div>
  );
}
