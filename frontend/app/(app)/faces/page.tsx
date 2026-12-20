"use client";

import { PageError, PageLoading } from "@/components/page-loading";
import { PageHeader } from "@/components/page-header";
import { FloatAboveFooter, PagedFooter } from "@/components/page-footer-bar";
import { PaginationModeToggle } from "@/components/pagination-mode-toggle";
import { Button } from "@/components/ui/button";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { DiscoverableMatchTiles } from "@/features/datasets/components/discoverable-matches-note";
import { FaceSelectionBar } from "@/features/faces/components/face-selection-bar";
import { FaceUploadSearchBar } from "@/features/faces/components/face-upload-search-bar";
import { FacesContainerInfinite } from "@/features/faces/components/faces-container-infinite";
import { FacesContainerPaginated } from "@/features/faces/components/faces-container-paginated";
import { columnsThatFit, useElementSize, useFitPage } from "@/hooks/use-fit-page";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { cn } from "@/lib/utils";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { MAX_BULK_FACES, useSearchController } from "@/features/faces/hooks/use-search-controller";
import type { FacePublic } from "@/features/faces/types";
import { PaginationModeType } from "@/types/common";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Loader2, ScanFace, X } from "lucide-react";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";
import { Fragment, useMemo, useState } from "react";
import { toast } from "sonner";

export default function FacesPage({ searchParams }: { searchParams: PageSearchParams }) {
  const [paginationMode, setPaginationMode] = useLocalStorageState<PaginationModeType>(
    "faces:paginationMode",
    "infinite"
  );
  const [isFiltersOpen, setIsFiltersOpen] = useState(false);

  const isPaged = paginationMode === "normal";
  const BulkBarFrame = isPaged ? FloatAboveFooter : Fragment;
  // a face card is its square crop over a 64px caption
  const [fitRef, fit] = useFitPage({
    minItemWidth: 170,
    maxItemWidth: 260,
    itemHeight: (width) => width + 64,
    gap: 16,
  });
  // infinite scroll: same card widths as pages, as many columns as fit
  const [widthRef, width] = useElementSize();
  const infiniteColumns = width ? columnsThatFit({ width: width.width, minItemWidth: 200, gap: 16 }) : 1;

  // ?similar=<faceId> deep link (person page, image viewer) seeds the first search.
  const initialSimilarId = usePageSearchParams(searchParams).get("similar");

  const {
    data,
    paginatedData,
    filters,
    setFilters,
    setDatasetIds,
    elsewhereCount,
    queryFace,
    actions,
    fetchAllIds,
    similarId,
    isPending,
    isFetching,
    error,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    currentPage,
    queryLabel,
    isSimilarityMode,
    discoverable,
  } = useSearchController(paginationMode, {
    initialSimilarId,
    pageSize: fit.pageSize,
  });

  const queryClient = useQueryClient();
  const retry = () => queryClient.invalidateQueries({ queryKey: ["faces"] });

  const totalFaces = data?.pages[0]?.total ?? paginatedData?.total ?? 0;

  const selection = useGridSelection();
  const isRejectedView = !!filters.rejectedOnly;
  // A new query or filter changes the result set, so an old selection would act on faces no longer shown.
  const resultSetKey = JSON.stringify({ similarId, queryFace, filters });
  const [prevResultSetKey, setPrevResultSetKey] = useState(resultSetKey);
  if (resultSetKey !== prevResultSetKey) {
    setPrevResultSetKey(resultSetKey);
    selection.clear();
  }
  const loadedFaces = useMemo<FacePublic[]>(
    () =>
      paginationMode === "infinite" ? (data?.pages.flatMap((page) => page.data) ?? []) : (paginatedData?.data ?? []),
    [paginationMode, data, paginatedData]
  );
  const loadedIds = useMemo(() => loadedFaces.map((face) => face.id), [loadedFaces]);

  // Similarity results are bounded by minSimilarity, so "select all" can reach past the loaded pages.
  const selectAllCount = isSimilarityMode ? Math.min(totalFaces, MAX_BULK_FACES) : loadedIds.length;
  const [isSelectingAll, setIsSelectingAll] = useState(false);
  const handleSelectAll = async () => {
    if (selectAllCount <= loadedIds.length) return selection.selectAll(loadedIds);
    setIsSelectingAll(true);
    try {
      selection.selectAll(await fetchAllIds());
      if (totalFaces > MAX_BULK_FACES)
        toast.info(
          `Selected the top ${MAX_BULK_FACES.toLocaleString()} matches -- raise the minimum similarity to narrow the rest`
        );
    } catch {
      toast.error("Couldn't load every match to select");
    } finally {
      setIsSelectingAll(false);
    }
  };

  return (
    <div className={isPaged ? "relative flex h-full flex-col" : "max-w-400 mx-auto px-6 relative pb-20"}>
      <div className={cn(isPaged && "mx-auto flex min-h-0 w-full max-w-400 flex-1 flex-col px-6")}>
        <PageHeader
          eyebrow="Faces"
          value={`${totalFaces.toLocaleString()} ${isRejectedView ? "rejected" : "faces"}`}
          accentClassName="text-annotation/80"
          sidebarAccentClassName="hover:text-annotation"
          extra={
            isSimilarityMode && (
              <button
                type="button"
                onClick={actions.clearSimilar}
                className="flex items-center gap-1.5 text-xs font-medium text-annotation bg-annotation/10 border border-annotation/20 rounded-full px-3 py-1.5 hover:bg-annotation/20 transition-colors"
              >
                <ScanFace size={12} />
                {queryLabel || "Similar to face"}
                <X size={10} />
              </button>
            )
          }
          actions={
            <div className="flex items-center gap-2">
              <DatasetSelect
                datasetIds={filters.datasets ?? []}
                placeholder="All datasets"
                discoverableCheck={discoverable.discoverableCheck}
                onChange={setDatasetIds}
              />
              <PaginationModeToggle
                mode={paginationMode}
                onToggle={() => setPaginationMode((p) => (p === "infinite" ? "normal" : "infinite"))}
                accentClassName="hover:text-annotation"
              />
            </div>
          }
        />

        {/* Upload search bar, with filters tucked behind its filter icon */}
        <div className="mt-4">
          <FaceUploadSearchBar
            onEmbeddingSelected={actions.handleEmbeddingSelected}
            isSearching={isPending}
            uploadedLabel={queryLabel}
            filters={filters}
            setFilters={setFilters}
            isSimilarityMode={isSimilarityMode}
            isFiltersOpen={isFiltersOpen}
            onToggleFilters={() => setIsFiltersOpen((v) => !v)}
            trailing={
              isSimilarityMode &&
              totalFaces > 0 &&
              selection.selectedIds.size === 0 && (
                <Button
                  variant="outline"
                  onClick={handleSelectAll}
                  disabled={isSelectingAll}
                  className="h-10 shrink-0 gap-1.5 text-xs text-muted-foreground hover:text-foreground"
                >
                  {isSelectingAll ? <Loader2 size={13} className="animate-spin" /> : <CheckCheck size={13} />}
                  Select all {selectAllCount.toLocaleString()}
                </Button>
              )
            }
          />
        </div>

        {/* Results */}
        <main className={cn("mt-6", isPaged && "flex min-h-0 flex-1 flex-col")}>
          {elsewhereCount > 0 && (
            <p className="mb-4 text-sm text-muted-foreground">
              {elsewhereCount.toLocaleString()} more {elsewhereCount === 1 ? "match" : "matches"} in your other
              datasets.{" "}
              <button type="button" onClick={() => setDatasetIds([])} className="text-primary hover:underline">
                Search all datasets
              </button>
            </p>
          )}
          <DiscoverableMatchTiles
            discoverableMatches={discoverable.discoverableMatches}
            isChecking={discoverable.isChecking}
            noun="face"
            className="mb-4"
          />
          <div ref={isPaged ? fitRef : widthRef} className={cn(isPaged && "mb-6 min-h-0 flex-1 overflow-y-auto")}>
            {error && !data && !paginatedData ? (
              <PageError
                title="Couldn’t load faces"
                body="The face index didn’t respond. This is usually temporary — try again."
                onRetry={retry}
              />
            ) : (isPending || (isPaged && !fit.pageSize)) && !data && !paginatedData ? (
              <PageLoading icon={ScanFace} label="Loading faces…" accent="annotation" onRetry={retry} />
            ) : paginationMode === "infinite" ? (
              <FacesContainerInfinite
                data={data}
                onSimilar={actions.handleSimilar}
                selection={selection}
                fetchNextPage={fetchNextPage}
                hasNextPage={hasNextPage}
                isFetchingNextPage={isFetchingNextPage}
                columns={infiniteColumns}
                isFullWidth
                onToggleFilters={() => setIsFiltersOpen(true)}
              />
            ) : (
              <FacesContainerPaginated
                data={paginatedData}
                onSimilar={actions.handleSimilar}
                selection={selection}
                columns={fit.columns}
                isFullWidth
                onToggleFilters={() => setIsFiltersOpen(true)}
              />
            )}
          </div>
          <BulkBarFrame>
            <FaceSelectionBar
              selection={selection}
              loadedIds={loadedIds}
              faces={loadedFaces}
              selectAllCount={selectAllCount}
              onSelectAll={handleSelectAll}
              isSelectingAll={isSelectingAll}
              isRejectedView={isRejectedView}
            />
          </BulkBarFrame>
        </main>
      </div>
      {isPaged && (
        <PagedFooter
          currentPage={currentPage}
          totalItems={paginatedData?.total ?? 0}
          itemsPerPage={fit.pageSize}
          onPageChange={actions.handlePageChange}
          isLoading={isFetching}
        />
      )}
    </div>
  );
}
