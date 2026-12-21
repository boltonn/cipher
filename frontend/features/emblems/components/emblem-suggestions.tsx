"use client";

import { EmptyState } from "@/components/empty-state";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { PageError } from "@/components/page-loading";
import { SelectionBar } from "@/components/selection-bar";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { ownerLabel } from "@/features/emblems/components/emblem-assigned";
import { OwnerPreviewSheet, suggestionReason } from "@/features/emblems/components/owner-preview-sheet";
import {
  useAssignEmblems,
  useEmblemSuggestions,
  useRejectEmblems,
  useReviewEmblemMatches,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem, EmblemSuggestion } from "@/features/emblems/types";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { cn } from "@/lib/utils";
import { ArrowRight, Ban, Building2, Check, MoreHorizontal, Replace, Sparkles, Users, X } from "lucide-react";
import { useState } from "react";

/** Look-alike copies shown as thumbnails; the rest are counted. */
const STRIP_SIZE = 3;

const suggestionKey = (suggestion: EmblemSuggestion) => `${suggestion.entityId}:${suggestion.emblems[0]?.id}`;

/** Proposed owners, one row per mark (its look-alike copies together) and owner; the owner opens beside the list. */
export function EmblemSuggestions({ datasetIds }: { datasetIds: string[] }) {
  // 56px thumbnails + the owner button's 4px padding, in 10px row padding and a 1px border
  const [fitRef, fit] = useFitPage({ itemHeight: 86, gap: 8 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useEmblemSuggestions(
    { datasets: datasetIds, page, limit: Math.min(fit.pageSize ?? 0, 100) },
    fit.pageSize !== undefined
  );
  const suggestions = data?.data ?? [];
  const keys = suggestions.map(suggestionKey);
  const selection = useGridSelection();
  const [viewing, setViewing] = useState<Emblem | null>(null);
  const [previewing, setPreviewing] = useState<EmblemSuggestion | null>(null);
  const closePreview = () => setPreviewing(null);
  const review = useReviewEmblemMatches(() => {
    selection.clear();
    closePreview();
  });
  const assign = useAssignEmblems(closePreview);
  const reject = useRejectEmblems(closePreview);
  const isBusy = review.isPending || assign.isPending || reject.isPending;
  const emblemIds = (suggestion: EmblemSuggestion) => suggestion.emblems.map((emblem) => emblem.id);
  const reviewOne = (suggestion: EmblemSuggestion, isAccepted: boolean) =>
    review.mutate({ matchIds: suggestion.matchIds, isAccepted });
  const reviewSelected = (isAccepted: boolean) =>
    review.mutate({
      matchIds: suggestions
        .filter((item) => selection.selectedIds.has(suggestionKey(item)))
        .flatMap((item) => item.matchIds),
      isAccepted,
    });

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={fitRef} className="mb-6 min-h-0 flex-1 overflow-y-auto">
        {isError ? (
          <PageError
            title="Couldn’t load suggestions"
            body="The request failed. This is usually temporary — try again."
            onRetry={() => refetch()}
          />
        ) : !isPending && suggestions.length === 0 ? (
          <EmptyState
            icon={Sparkles}
            title="No suggestions to review"
            body="Owners are proposed by `match-emblems`: by a name read in the emblem, or by looking like emblems you assigned."
          />
        ) : (
          <div className="flex flex-col gap-2">
            {suggestions.map((suggestion) => (
              <SuggestionRow
                key={suggestionKey(suggestion)}
                suggestion={suggestion}
                isSelected={selection.selectedIds.has(suggestionKey(suggestion))}
                isPreviewing={previewing !== null && suggestionKey(previewing) === suggestionKey(suggestion)}
                onToggle={(range) => selection.toggle(suggestionKey(suggestion), keys, range)}
                onOpen={setViewing}
                onPreview={() => setPreviewing(suggestion)}
                onReview={(isAccepted) => reviewOne(suggestion, isAccepted)}
                onReject={() => reject.mutate(emblemIds(suggestion))}
                isBusy={isBusy}
              />
            ))}
          </div>
        )}
        <SelectionBar selection={selection} loadedIds={keys}>
          <Button size="sm" className="h-7 gap-1 px-2 text-[11px]" onClick={() => reviewSelected(true)}>
            <Check size={12} /> Accept
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="h-7 gap-1 px-2 text-[11px] text-destructive hover:text-destructive"
            onClick={() => reviewSelected(false)}
          >
            <X size={12} /> Reject
          </Button>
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
      <OwnerPreviewSheet
        suggestion={previewing}
        datasetIds={datasetIds}
        onClose={closePreview}
        onReview={reviewOne}
        onAssign={(suggestion, entityId, entityName) =>
          assign.mutate({ emblemIds: emblemIds(suggestion), entityId, entityName })
        }
        onReject={(suggestion) => reject.mutate(emblemIds(suggestion))}
        isBusy={isBusy}
      />
    </div>
  );
}

function SuggestionRow({
  suggestion,
  isSelected,
  isPreviewing,
  onToggle,
  onOpen,
  onPreview,
  onReview,
  onReject,
  isBusy,
}: {
  suggestion: EmblemSuggestion;
  isSelected: boolean;
  isPreviewing: boolean;
  onToggle: (range: boolean) => void;
  onOpen: (emblem: Emblem) => void;
  onPreview: () => void;
  onReview: (isAccepted: boolean) => void;
  onReject: () => void;
  isBusy: boolean;
}) {
  const hidden = suggestion.emblems.length - STRIP_SIZE;
  const isClub = suggestion.entityType === "group";
  const OwnerIcon = isClub ? Users : Building2;
  const reason = suggestionReason(suggestion);

  return (
    <div
      className={cn(
        "group flex items-center gap-3 rounded-xl border border-annotation/30 bg-muted/40 px-3 py-2.5",
        (isSelected || isPreviewing) && "border-primary ring-2 ring-primary/40"
      )}
    >
      <Checkbox
        aria-label={isSelected ? "Deselect suggestion" : "Select suggestion"}
        checked={isSelected}
        onClick={(e) => {
          e.preventDefault();
          onToggle(e.shiftKey);
        }}
        className={cn(
          "bg-background transition-opacity",
          !isSelected && "opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
        )}
      />
      {/* fixed width (3 copies + "+N") so the owners line up down the page */}
      <div className="flex w-53 shrink-0 items-center gap-1.5">
        {suggestion.emblems.slice(0, STRIP_SIZE).map((emblem) => (
          <EmblemImage
            key={emblem.id}
            emblem={emblem}
            onOpen={() => onOpen(emblem)}
            className="h-14 w-14 rounded-lg border border-border/60 hover:border-primary/40"
          />
        ))}
        {hidden > 0 && <span className="px-1 text-xs tabular-nums text-muted-foreground">+{hidden}</span>}
      </div>
      <ArrowRight size={14} className="shrink-0 text-muted-foreground" />
      <button
        type="button"
        onClick={onPreview}
        title="Compare with the owner, beside the list"
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg p-1 text-left hover:bg-muted"
      >
        {suggestion.ownerEmblemId ? (
          <EmblemImage
            emblem={{ id: suggestion.ownerEmblemId }}
            className="h-14 w-14 shrink-0 rounded-lg border border-border/60"
          />
        ) : (
          <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-lg border border-dashed border-border text-muted-foreground">
            <OwnerIcon size={18} />
          </span>
        )}
        <span className="min-w-0 space-y-0.5">
          <span className="block truncate text-sm font-semibold text-foreground">
            {ownerLabel(suggestion.entityName)}
          </span>
          <span className="flex items-center gap-1 truncate text-xs text-annotation" title={reason}>
            <Sparkles size={11} className="shrink-0" />
            <span className="truncate">{reason}</span>
          </span>
          <span className="block truncate text-xs text-muted-foreground">
            {isClub ? "Club" : "Organization"} · seen in {suggestion.documentCount.toLocaleString()} document
            {suggestion.documentCount === 1 ? "" : "s"}
          </span>
        </span>
      </button>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button size="sm" disabled={isBusy} onClick={() => onReview(true)} className="h-8 gap-1.5 text-xs">
          <Check size={13} /> Accept
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={isBusy}
          onClick={() => onReview(false)}
          title="Not this owner; the emblem stays unidentified"
          className="h-8 gap-1.5 text-xs"
        >
          <X size={13} /> Reject
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="icon" variant="ghost" disabled={isBusy} aria-label="More" className="h-8 w-8">
              <MoreHorizontal size={14} />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuItem onSelect={onPreview} className="gap-2 text-xs">
              <Replace size={13} /> Different owner…
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={onReject} className="gap-2 text-xs text-destructive focus:text-destructive">
              <Ban size={13} /> Not an emblem
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  );
}
