"use client";

import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { EmblemImage } from "@/features/emblems/components/emblem-image";
import { ownerLabel } from "@/features/emblems/components/emblem-assigned";
import { OwnerPicker } from "@/features/emblems/components/owner-picker";
import { useEmblems } from "@/features/emblems/hooks/use-emblems";
import type { EmblemSuggestion } from "@/features/emblems/types";
import { useEntity } from "@/features/entities/hooks/use-entities";
import { Ban, Building2, Check, ExternalLink, Sparkles, Users, X } from "lucide-react";
import Link from "next/link";

/**
 * Why the machine proposed this owner, in words: the name read in it, the owner the vision model knows
 * the logo as (no readable name), or a look-alike of the owner's emblems. `short` fits an emblem card.
 */
export function suggestionReason(suggestion: EmblemSuggestion, { short = false }: { short?: boolean } = {}) {
  if (suggestion.matchMethod === "name") {
    const wordmark = suggestion.emblems.find((item) => item.wordmark)?.wordmark;
    if (wordmark) return short ? `“${wordmark}”` : `Reads “${wordmark}”`;
    const owner = suggestion.emblems.find((item) => item.suggestedOwner)?.suggestedOwner;
    if (owner)
      return short
        ? `${owner} logo?`
        : `No name written in it; the local image model (Gemma) recognized the design as ${owner}’s. It gives no reason, so check the image`;
    return "Name matches";
  }
  const score = Math.round(suggestion.similarityScore * 100);
  return short ? `Looks alike ${score}%` : `Looks like its emblems (${score}%)`;
}

/** The owner's name as read in the emblem: what to search for a different owner. */
function readName(suggestion: EmblemSuggestion) {
  const emblem = suggestion.emblems.find((item) => item.suggestedOwner || item.wordmark);
  return emblem?.suggestedOwner || emblem?.wordmark || "";
}

/** Aliases and the owner's emblems shown before "+N more". */
const ALIAS_LIMIT = 6;
const EMBLEM_LIMIT = 6;

/** The proposed owner beside its suggestion, to check it without leaving the list; decide from here too. */
export function OwnerPreviewSheet({
  suggestion,
  datasetIds,
  onClose,
  onReview,
  onAssign,
  onReject,
  isBusy,
}: {
  suggestion: EmblemSuggestion | null;
  datasetIds: string[];
  onClose: () => void;
  onReview: (suggestion: EmblemSuggestion, isAccepted: boolean) => void;
  onAssign: (suggestion: EmblemSuggestion, entityId: string, entityName: string) => void;
  onReject: (suggestion: EmblemSuggestion) => void;
  isBusy: boolean;
}) {
  const { data: owner, isPending } = useEntity(suggestion?.entityId);
  const ownerEmblems = useEmblems(
    { entityId: suggestion?.entityId, status: "assigned", page: 1, limit: EMBLEM_LIMIT },
    !!suggestion
  );
  const hiddenEmblems = (ownerEmblems.data?.total ?? 0) - EMBLEM_LIMIT;
  const isClub = suggestion?.entityType === "group";
  const OwnerIcon = isClub ? Users : Building2;
  const hiddenAliases = (owner?.aliases.length ?? 0) - ALIAS_LIMIT;

  return (
    // beside the list, not over it: the list stays sharp and usable, and clicking it doesn't close the panel
    <Sheet modal={false} open={!!suggestion} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        hasOverlay={false}
        onInteractOutside={(event) => event.preventDefault()}
        className="gap-0 overflow-hidden p-0 shadow-2xl data-[side=right]:sm:max-w-lg"
      >
        {suggestion && (
          <div className="flex h-full flex-col">
            <SheetHeader className="border-b border-border p-4">
              <SheetTitle className="flex items-center gap-2 pr-6">
                <OwnerIcon size={16} className="shrink-0 text-muted-foreground" />
                <span className="truncate">{ownerLabel(suggestion.entityName)}</span>
              </SheetTitle>
              <SheetDescription className="flex items-center gap-2">
                {isClub ? "Club" : "Organization"}
                <Link
                  href={isClub ? `/entities/${suggestion.entityId}` : `/organizations/${suggestion.entityId}`}
                  target="_blank"
                  className="ml-auto flex items-center gap-1 text-xs text-primary hover:underline"
                >
                  Full page <ExternalLink size={11} />
                </Link>
              </SheetDescription>
            </SheetHeader>
            <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">Suggested emblem</h3>
                <div className="flex flex-wrap gap-2">
                  {suggestion.emblems.slice(0, 6).map((emblem) => (
                    <EmblemImage
                      key={emblem.id}
                      emblem={emblem}
                      className="h-20 w-20 rounded-lg border border-border"
                    />
                  ))}
                </div>
                <p className="flex items-center gap-1 text-xs text-annotation">
                  <Sparkles size={12} className="shrink-0" />
                  {suggestionReason(suggestion)}
                </p>
              </section>
              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">Also known as</h3>
                {isPending ? (
                  <Skeleton className="h-5 w-2/3" />
                ) : owner?.aliases.length ? (
                  <p className="text-sm text-foreground">
                    {owner.aliases.slice(0, ALIAS_LIMIT).join(" · ")}
                    {hiddenAliases > 0 && <span className="text-muted-foreground"> +{hiddenAliases} more</span>}
                  </p>
                ) : (
                  <p className="text-sm text-muted-foreground">No other names</p>
                )}
              </section>
              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">Its emblems</h3>
                {ownerEmblems.isPending ? (
                  <Skeleton className="h-20 w-2/3" />
                ) : ownerEmblems.data?.data.length ? (
                  <div className="flex flex-wrap items-center gap-2">
                    {ownerEmblems.data.data.map((emblem) => (
                      <EmblemImage
                        key={emblem.id}
                        emblem={emblem}
                        className="h-20 w-20 rounded-lg border border-border"
                      />
                    ))}
                    {hiddenEmblems > 0 && (
                      <span className="px-1 text-xs tabular-nums text-muted-foreground">+{hiddenEmblems} more</span>
                    )}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">None yet: accepting makes this its first</p>
                )}
              </section>
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-border p-4">
              <Button
                size="sm"
                disabled={isBusy}
                onClick={() => onReview(suggestion, true)}
                className="h-8 gap-1.5 text-xs"
              >
                <Check size={13} /> Accept
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={isBusy}
                onClick={() => onReview(suggestion, false)}
                className="h-8 gap-1.5 text-xs"
              >
                <X size={13} /> Reject
              </Button>
              <OwnerPicker
                key={`${suggestion.entityId}:${suggestion.emblems[0]?.id}`}
                datasetIds={datasetIds}
                initialQuery={readName(suggestion)}
                disabled={isBusy}
                placeholder="Different owner…"
                onSelect={(entityId, entityName) => onAssign(suggestion, entityId, entityName)}
                className="w-44"
              />
              <Button
                size="sm"
                variant="ghost"
                disabled={isBusy}
                onClick={() => onReject(suggestion)}
                className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              >
                <Ban size={13} /> Not an emblem
              </Button>
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
