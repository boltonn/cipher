"use client";

import { EmptyState } from "@/components/empty-state";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { PageError } from "@/components/page-loading";
import { SelectionBar } from "@/components/selection-bar";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { ownerLabel } from "@/features/emblems/components/emblem-assigned";
import { OwnerPicker, type PossibleOwner } from "@/features/emblems/components/owner-picker";
import { OwnerPreviewSheet, suggestionReason } from "@/features/emblems/components/owner-preview-sheet";
import {
  useAssignEmblems,
  useEmblemSuggestions,
  useRejectEmblems,
  useReviewEmblemMatches,
  useSeparateEmblems,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem, EmblemSuggestion } from "@/features/emblems/types";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { cn } from "@/lib/utils";
import { ArrowRight, Ban, Building2, Check, Sparkles, Users, X } from "lucide-react";
import { useState } from "react";

/** Look-alike copies shown as thumbnails; the rest are counted. */
const STRIP_SIZE = 2;

const suggestionKey = (suggestion: EmblemSuggestion) => `${suggestion.entityId}:${suggestion.emblems[0]?.id}`;

/** Proposed owners, one row per mark (its look-alike copies together) and owner; the owner opens beside the list. */
export function EmblemSuggestions({ datasetIds }: { datasetIds: string[] }) {
  // the owner's three text lines (56px) in the owner button's 4px padding, 10px row padding and a 1px border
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
  const separate = useSeparateEmblems();
  const isBusy = review.isPending || assign.isPending || reject.isPending || separate.isPending;
  // other owners proposed for the same images: the first choices under "Different owner"
  const alternativesTo = (suggestion: EmblemSuggestion) =>
    suggestions.filter(
      (other) =>
        other.entityId !== suggestion.entityId &&
        other.emblems.some((emblem) => suggestion.emblems.some((mine) => mine.id === emblem.id))
    );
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
            body="The Emblem owners step proposes owners: from a name read in the emblem, or from looking like emblems you assigned."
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
                onAssign={(entityId, entityName) =>
                  assign.mutate({ emblemIds: emblemIds(suggestion), entityId, entityName })
                }
                onReject={() => reject.mutate(emblemIds(suggestion))}
                alternatives={alternativesTo(suggestion).map((other) => ({
                  id: other.entityId,
                  displayName: other.entityName,
                  entityType: other.entityType,
                  reason: "also proposed",
                }))}
                datasetIds={datasetIds}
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
            <X size={12} /> Wrong owner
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
        alternatives={previewing ? alternativesTo(previewing) : []}
        datasetIds={datasetIds}
        onClose={closePreview}
        onReview={(matchIds, isAccepted) => review.mutate({ matchIds, isAccepted })}
        onAssign={(ids, entityId, entityName) => assign.mutate({ emblemIds: ids, entityId, entityName })}
        onReject={(ids) => reject.mutate(ids)}
        onSeparate={(emblems) => separate.mutate(emblems, { onSuccess: closePreview })}
        onOpen={setViewing}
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
  onAssign,
  onReject,
  alternatives,
  datasetIds,
  isBusy,
}: {
  suggestion: EmblemSuggestion;
  isSelected: boolean;
  isPreviewing: boolean;
  onToggle: (range: boolean) => void;
  onOpen: (emblem: Emblem) => void;
  onPreview: () => void;
  onReview: (isAccepted: boolean) => void;
  onAssign: (entityId: string, entityName: string) => void;
  onReject: () => void;
  alternatives: PossibleOwner[];
  datasetIds: string[];
  isBusy: boolean;
}) {
  const hidden = suggestion.emblems.length - STRIP_SIZE;
  const isClub = suggestion.entityType === "group";
  const OwnerIcon = isClub ? Users : Building2;
  const reason = suggestionReason(suggestion);

  return (
    <div
      className={cn(
        "group flex items-center gap-3 rounded-xl border border-border bg-muted/40 px-3 py-2.5",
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
      {/* fixed width (2 wide tiles + "+N") so the owners line up down the page; wide tiles keep wordmarks legible */}
      <div className="flex w-60 shrink-0 items-center gap-1.5">
        {suggestion.emblems.slice(0, STRIP_SIZE).map((emblem) => (
          <EmblemImage
            key={emblem.id}
            emblem={emblem}
            onOpen={() => onOpen(emblem)}
            className="h-14 w-24 rounded-lg border border-border/60 hover:border-primary/40"
          />
        ))}
        {hidden > 0 && (
          <button
            type="button"
            onClick={onPreview}
            title={`See all ${suggestion.emblems.length} look-alike images, and separate any that aren't the same logo`}
            className="rounded px-1 text-xs tabular-nums text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            +{hidden}
          </button>
        )}
      </div>
      <ArrowRight size={14} className="shrink-0 text-muted-foreground" />
      <div className="flex min-w-0 flex-1 items-center gap-3 px-2 py-1">
        {/* the owner's own emblem when it has one, to compare at a glance; else just its type */}
        <button
          type="button"
          onClick={onPreview}
          title="Compare with the owner, beside the list"
          className="shrink-0 rounded-md hover:ring-2 hover:ring-primary/40"
        >
          {suggestion.ownerEmblemId ? (
            <EmblemImage
              emblem={{ id: suggestion.ownerEmblemId }}
              className="h-10 w-14 rounded-md border border-border/60"
            />
          ) : (
            <span
              title="It has no emblem yet"
              className="flex h-10 w-14 items-center justify-center text-muted-foreground/60"
            >
              <OwnerIcon size={16} />
            </span>
          )}
        </button>
        <span className="min-w-0 space-y-0.5">
          <button
            type="button"
            onClick={onPreview}
            title="Compare with the owner, beside the list"
            className="block max-w-full truncate text-left text-sm font-semibold text-foreground hover:text-primary"
          >
            {ownerLabel(suggestion.entityName)}
          </button>
          {/* the model's reason links to where the emblem was found, to check it in context */}
          <button
            type="button"
            onClick={() => suggestion.emblems[0] && onOpen(suggestion.emblems[0])}
            title={`${reason} — open the file it was found in`}
            className="flex max-w-full items-center gap-1 text-left text-xs text-annotation hover:underline"
          >
            <Sparkles size={11} className="shrink-0" />
            <span className="truncate">{reason}</span>
          </button>
          <span className="block truncate text-xs text-muted-foreground">
            {isClub ? "Club" : "Organization"} · seen in {suggestion.documentCount.toLocaleString()} document
            {suggestion.documentCount === 1 ? "" : "s"}
          </span>
        </span>
      </div>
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
          <X size={13} /> Wrong owner
        </Button>
        <OwnerPicker
          datasetIds={datasetIds}
          initialQuery={suggestion.emblems.find((emblem) => emblem.wordmark)?.wordmark ?? ""}
          possible={alternatives}
          excludeIds={[suggestion.entityId]}
          placeholder="Different owner…"
          disabled={isBusy}
          onSelect={onAssign}
          className="w-40"
        />
        <Button
          size="sm"
          variant="ghost"
          disabled={isBusy}
          onClick={onReject}
          className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
        >
          <Ban size={13} /> Not an emblem
        </Button>
      </div>
    </div>
  );
}
