"use client";

import { EmptyState } from "@/components/empty-state";
import { FilterBar, FilterChoice, FilterPill } from "@/components/filter-group";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { PageError } from "@/components/page-loading";
import { SelectionBar } from "@/components/selection-bar";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { OwnerPicker } from "@/features/emblems/components/owner-picker";
import {
  useEmblems,
  useSetPrimaryEmblem,
  useUnassignEmblems,
  useUnrejectEmblems,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem } from "@/features/emblems/types";
import { useEntity } from "@/features/entities/hooks/use-entities";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { cn } from "@/lib/utils";
import { Ban, Building2, CircleUserRound, RotateCcw, Shield, Sparkles, Unlink } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

export type AssignedView = "assigned" | "rejected";

export interface AssignedFilters {
  view: AssignedView;
  entityId?: string;
}

/** An owner's name, or a neutral label when it has none. */
export const ownerLabel = (name: string | null | undefined) => name || "Unnamed";

/** "Not an emblem" -- amber when the model decided it, plain when an analyst did. */
export function RejectedLabel({ emblem }: { emblem: Emblem }) {
  const isMachine = emblem.rejectionMethod === "automatic";
  return (
    <span
      className={cn("flex items-center gap-1 text-[11px]", isMachine ? "text-annotation" : "text-muted-foreground")}
    >
      {isMachine ? <Sparkles size={11} className="shrink-0" /> : <Ban size={11} className="shrink-0" />}
      {isMachine ? "Not an emblem (machine)" : "Not an emblem"}
    </span>
  );
}

/** Emblems with an owner (or marked not an emblem), filterable by owner, with unassign / restore. */
export function EmblemAssigned({
  datasetIds,
  filters,
  onFiltersChange,
}: {
  datasetIds: string[];
  filters: AssignedFilters;
  onFiltersChange: (filters: AssignedFilters) => void;
}) {
  const isRejected = filters.view === "rejected";
  // a card is a square image over a ~72px caption
  const [fitRef, fit] = useFitPage({ minItemWidth: 160, maxItemWidth: 220, itemHeight: (w) => w + 72, gap: 12 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useEmblems(
    {
      datasets: datasetIds,
      status: filters.view,
      entityId: isRejected ? undefined : filters.entityId,
      page,
      limit: Math.min(fit.pageSize ?? 0, 200),
    },
    fit.pageSize !== undefined
  );
  const { data: owner } = useEntity(filters.entityId);
  const emblems = data?.data ?? [];
  const ids = emblems.map((emblem) => emblem.id);
  const selection = useGridSelection();
  const unassign = useUnassignEmblems(selection.clear);
  const unreject = useUnrejectEmblems(selection.clear);
  const setPrimary = useSetPrimaryEmblem();
  const [viewing, setViewing] = useState<Emblem | null>(null);
  const change = (next: AssignedFilters) => {
    selection.clear();
    setPage(1);
    onFiltersChange(next);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <FilterBar>
        <FilterPill
          label="Status"
          icon={Shield}
          summary={isRejected ? "Not emblems" : "Assigned"}
          active={isRejected}
          menu
        >
          <FilterChoice<AssignedView>
            value={filters.view}
            options={[
              { value: "assigned", label: "Assigned" },
              { value: "rejected", label: "Not emblems" },
            ]}
            onChange={(view) => change({ ...filters, view })}
          />
        </FilterPill>
        {!isRejected && (
          <FilterPill
            label="Owner"
            icon={Building2}
            summary={filters.entityId ? ownerLabel(owner?.displayName) : undefined}
            onClear={() => change({ ...filters, entityId: undefined })}
            contentClassName="w-72 p-0"
          >
            <OwnerPicker
              datasetIds={datasetIds}
              placeholder="Search organizations and clubs…"
              onSelect={(entityId) => change({ ...filters, entityId })}
            />
          </FilterPill>
        )}
      </FilterBar>

      <div ref={fitRef} className="mb-6 min-h-0 flex-1 overflow-y-auto">
        {isError ? (
          <PageError
            title="Couldn’t load emblems"
            body="The request failed. This is usually temporary — try again."
            onRetry={() => refetch()}
          />
        ) : !isPending && emblems.length === 0 ? (
          <EmptyState
            icon={isRejected ? Ban : Shield}
            title={isRejected ? "Nothing marked" : "No assigned emblems"}
            body={
              isRejected
                ? "Images you (or the model) mark “not an emblem” appear here."
                : "Emblems you assign to an organization or club, or whose suggested owner you accept, appear here."
            }
          />
        ) : (
          <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${fit.columns}, minmax(0, 1fr))` }}>
            {emblems.map((emblem) => {
              const isSelected = selection.selectedIds.has(emblem.id);
              return (
                <div
                  key={emblem.id}
                  className={cn(
                    "group relative overflow-hidden rounded-xl border border-border/50 bg-muted/40 hover:border-primary/40",
                    isSelected && "border-primary ring-2 ring-primary/40"
                  )}
                >
                  <Checkbox
                    aria-label={isSelected ? "Deselect emblem" : "Select emblem"}
                    checked={isSelected}
                    onClick={(e) => {
                      e.preventDefault();
                      selection.toggle(emblem.id, ids, e.shiftKey);
                    }}
                    className={cn(
                      "absolute right-2 top-2 z-10 bg-background transition-opacity",
                      !isSelected && "opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                    )}
                  />
                  <EmblemImage
                    emblem={emblem}
                    onOpen={() => setViewing(emblem)}
                    isDimmed={isRejected}
                    className="w-full"
                  />
                  <div className="space-y-1 border-t border-border/50 p-2.5">
                    {isRejected ? (
                      <RejectedLabel emblem={emblem} />
                    ) : (
                      <Link
                        href={`/entities/${emblem.entityId}`}
                        className={cn(
                          "flex items-center gap-1 truncate text-xs font-semibold hover:text-primary",
                          emblem.assignmentMethod === "automatic" ? "text-annotation" : "text-foreground"
                        )}
                      >
                        {emblem.isPrimary && <CircleUserRound size={12} className="shrink-0 text-primary" />}
                        <span className="truncate">{ownerLabel(emblem.entityName)}</span>
                      </Link>
                    )}
                    <div className="flex items-center gap-1">
                      {isRejected ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={unreject.isPending}
                          onClick={() => unreject.mutate([emblem.id])}
                          className="h-7 gap-1 px-2 text-[11px] text-muted-foreground"
                        >
                          <RotateCcw size={12} /> Undo
                        </Button>
                      ) : (
                        <>
                          {!emblem.isPrimary && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={setPrimary.isPending}
                              onClick={() => setPrimary.mutate(emblem.id)}
                              className="h-7 gap-1 px-2 text-[11px] text-muted-foreground"
                            >
                              <CircleUserRound size={12} /> Make avatar
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={unassign.isPending}
                            onClick={() => unassign.mutate([emblem.id])}
                            className="h-7 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
                          >
                            <Unlink size={12} /> Unassign
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
        <SelectionBar selection={selection} loadedIds={ids}>
          {isRejected ? (
            <Button
              size="sm"
              className="h-7 gap-1 px-2 text-[11px]"
              onClick={() => unreject.mutate([...selection.selectedIds])}
            >
              <RotateCcw size={12} /> Undo
            </Button>
          ) : (
            <Button
              size="sm"
              variant="ghost"
              className="h-7 gap-1 px-2 text-[11px] text-destructive hover:text-destructive"
              onClick={() => unassign.mutate([...selection.selectedIds])}
            >
              <Unlink size={12} /> Unassign
            </Button>
          )}
        </SelectionBar>
      </div>
      <FooterSlotPortal>
        <PagedFooter
          currentPage={page}
          totalItems={data?.total ?? 0}
          itemsPerPage={fit.pageSize}
          onPageChange={setPage}
          isLoading={isFetching}
        />
      </FooterSlotPortal>
      <EmblemFileViewer emblem={viewing} onClose={() => setViewing(null)} />
    </div>
  );
}
