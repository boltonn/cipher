"use client";

import { Pagination } from "@/components/pagination";
import { Button } from "@/components/ui/button";
import { Section } from "@/features/entities/components/section";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { suggestionReason } from "@/features/emblems/components/owner-preview-sheet";
import {
  useEmblems,
  useEmblemSuggestions,
  useReviewEmblemMatches,
  useSetPrimaryEmblem,
  useUnassignEmblems,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem, EmblemSuggestion } from "@/features/emblems/types";
import { cn } from "@/lib/utils";
import { Check, CircleUserRound, Shield, Sparkles, Unlink, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

const ENTITY_EMBLEMS_PAGE_SIZE = 6;

/**
 * An organization's or club's emblems (dossier preview): make one its avatar, or unassign. Below them, the
 * marks `match-emblems` proposed for it (amber, machine suggestions), each accepted or rejected in place.
 */
export function EntityEmblems({ entityId }: { entityId: string }) {
  const [page, setPage] = useState(1);
  const { data, isFetching } = useEmblems({
    entityId,
    status: "assigned",
    page,
    limit: ENTITY_EMBLEMS_PAGE_SIZE,
  });
  const setPrimary = useSetPrimaryEmblem();
  const unassign = useUnassignEmblems();
  const [viewing, setViewing] = useState<Emblem | null>(null);
  const [suggestionPage, setSuggestionPage] = useState(1);
  const { data: suggestionData, isFetching: suggestionsFetching } = useEmblemSuggestions({
    entityId,
    page: suggestionPage,
    limit: ENTITY_EMBLEMS_PAGE_SIZE,
  });
  const review = useReviewEmblemMatches();
  const emblems = data?.data ?? [];
  const suggestions = suggestionData?.data ?? [];
  const suggestionTotal = suggestionData?.total ?? 0;
  if (emblems.length === 0 && page === 1 && suggestionTotal === 0) return null;

  return (
    <Section
      id="emblems"
      title="Emblems"
      icon={<Shield size={14} className="text-primary" />}
      count={data?.total}
      action={
        <Button asChild variant="ghost" size="sm" className="h-7 text-xs font-medium text-primary hover:text-primary">
          <Link href={`/organizations/emblems?entityId=${entityId}`}>See all</Link>
        </Button>
      }
    >
      {emblems.length > 0 && (
        <>
          <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
            {emblems.map((emblem) => (
              <div
                key={emblem.id}
                className={cn(
                  "overflow-hidden rounded-xl border border-border/50 bg-muted/40",
                  emblem.isPrimary && "border-primary/50"
                )}
              >
                <EmblemImage emblem={emblem} onOpen={() => setViewing(emblem)} className="w-full" />
                <div className="flex items-center justify-between gap-1 border-t border-border/50 px-1.5 py-1">
                  {emblem.isPrimary ? (
                    <span className="flex items-center gap-1 px-1 text-[11px] text-primary">
                      <CircleUserRound size={12} /> Avatar
                    </span>
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={setPrimary.isPending}
                      onClick={() => setPrimary.mutate(emblem.id)}
                      className="h-7 gap-1 px-1.5 text-[11px] text-muted-foreground"
                    >
                      <CircleUserRound size={12} /> Make avatar
                    </Button>
                  )}
                  <Button
                    size="icon"
                    variant="ghost"
                    title="Unassign"
                    aria-label="Unassign"
                    disabled={unassign.isPending}
                    onClick={() => unassign.mutate([emblem.id])}
                    className="h-7 w-7 text-muted-foreground hover:text-destructive"
                  >
                    <Unlink size={12} />
                  </Button>
                </div>
              </div>
            ))}
          </div>
          <Pagination
            variant="compact"
            showRange
            currentPage={page}
            totalItems={data?.total ?? 0}
            itemsPerPage={ENTITY_EMBLEMS_PAGE_SIZE}
            onPageChange={setPage}
            isLoading={isFetching}
            className="mt-3 pb-0"
          />
        </>
      )}
      {suggestionTotal > 0 && (
        <div className={cn(emblems.length > 0 && "mt-5")}>
          <p className="mb-2 flex items-center gap-1.5 text-[11px] font-medium text-annotation">
            <Sparkles size={12} /> Suggested
            <span className="tabular-nums text-muted-foreground">{suggestionTotal.toLocaleString()}</span>
          </p>
          <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
            {suggestions.map((suggestion) => (
              <SuggestedEmblem
                key={suggestion.matchIds[0]}
                suggestion={suggestion}
                onOpen={setViewing}
                onReview={(isAccepted) => review.mutate({ matchIds: suggestion.matchIds, isAccepted })}
                isBusy={review.isPending}
              />
            ))}
          </div>
          <Pagination
            variant="compact"
            showRange
            currentPage={suggestionPage}
            totalItems={suggestionTotal}
            itemsPerPage={ENTITY_EMBLEMS_PAGE_SIZE}
            onPageChange={setSuggestionPage}
            isLoading={suggestionsFetching}
            className="mt-3 pb-0"
          />
        </div>
      )}
      <EmblemFileViewer emblem={viewing} onClose={() => setViewing(null)} />
    </Section>
  );
}

/** One proposed mark (its look-alike copies counted), with why it was proposed and Accept / Reject. */
function SuggestedEmblem({
  suggestion,
  onOpen,
  onReview,
  isBusy,
}: {
  suggestion: EmblemSuggestion;
  onOpen: (emblem: Emblem) => void;
  onReview: (isAccepted: boolean) => void;
  isBusy: boolean;
}) {
  const [first] = suggestion.emblems;
  const copies = suggestion.emblems.length;
  const reason = suggestionReason(suggestion);
  const caption = suggestionReason(suggestion, { short: true });
  return (
    <div className="overflow-hidden rounded-xl border border-annotation/40 bg-muted/40">
      <div className="relative">
        {first && <EmblemImage emblem={first} onOpen={() => onOpen(first)} className="w-full" />}
        {copies > 1 && (
          <span className="absolute right-1.5 top-1.5 rounded-md bg-black/60 px-1.5 py-0.5 text-[11px] tabular-nums text-white">
            ×{copies}
          </span>
        )}
      </div>
      <div className="flex items-center gap-1 border-t border-border/50 px-1.5 py-1">
        <span className="min-w-0 flex-1 truncate px-1 text-[11px] text-annotation" title={reason}>
          {caption}
        </span>
        <Button
          size="icon"
          variant="ghost"
          title="Accept: assign it to this owner"
          aria-label="Accept"
          disabled={isBusy}
          onClick={() => onReview(true)}
          className="h-7 w-7 shrink-0 text-muted-foreground hover:text-primary"
        >
          <Check size={13} />
        </Button>
        <Button
          size="icon"
          variant="ghost"
          title="Reject: not this owner's emblem"
          aria-label="Reject"
          disabled={isBusy}
          onClick={() => onReview(false)}
          className="h-7 w-7 shrink-0 text-muted-foreground hover:text-destructive"
        >
          <X size={13} />
        </Button>
      </div>
    </div>
  );
}
