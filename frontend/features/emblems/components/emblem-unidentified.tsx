"use client";

import { EmptyState } from "@/components/empty-state";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { PageError } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { CreateOwnerDialog, type CreateOwnerTarget } from "@/features/emblems/components/create-owner-dialog";
import { EmblemGroupGrid } from "@/features/emblems/components/emblem-group-grid";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { OwnerPicker } from "@/features/emblems/components/owner-picker";
import {
  useAssignEmblems,
  useRejectEmblems,
  useSeparateEmblems,
  useUnidentifiedEmblems,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem, EmblemCluster } from "@/features/emblems/types";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { cn } from "@/lib/utils";
import { Ban, Building2, HelpCircle, Sparkles, Split } from "lucide-react";
import { useState } from "react";

/** Members of a cluster shown as thumbnails; the rest are counted. */
const STRIP_SIZE = 3;

/** Look-alike unassigned emblems, one card per mark, most-seen first: name the owner or dismiss the mark. */
export function EmblemUnidentified({ datasetIds }: { datasetIds: string[] }) {
  // a 64px thumbnail strip in 12px padding and a 1px border
  const [fitRef, fit] = useFitPage({ itemHeight: 90, gap: 8 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useUnidentifiedEmblems(
    { datasets: datasetIds, page, limit: Math.min(fit.pageSize ?? 0, 100) },
    fit.pageSize !== undefined
  );
  const clusters = data?.data ?? [];
  const [viewing, setViewing] = useState<Emblem | null>(null);
  const [creating, setCreating] = useState<CreateOwnerTarget | null>(null);
  const [checking, setChecking] = useState<EmblemCluster | null>(null);
  const clusterKey = (cluster: EmblemCluster) => cluster.emblems[0]?.id ?? "";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={fitRef} className="mb-6 min-h-0 flex-1 overflow-y-auto">
        {isError ? (
          <PageError
            title="Couldn’t load unidentified emblems"
            body="The request failed. This is usually temporary — try again."
            onRetry={() => refetch()}
          />
        ) : !isPending && clusters.length === 0 ? (
          <EmptyState
            icon={HelpCircle}
            title="No unidentified emblems"
            body="Emblems that the Emblems step found with no owner or proposal yet appear here, look-alikes grouped together."
          />
        ) : (
          <div className="flex flex-col gap-2">
            {clusters.map((cluster) => (
              <ClusterRow
                key={clusterKey(cluster)}
                cluster={cluster}
                datasetIds={datasetIds}
                isChecking={checking !== null && clusterKey(checking) === clusterKey(cluster)}
                onOpen={setViewing}
                onCheck={() => setChecking(cluster)}
                onCreate={() => setCreating({ emblems: cluster.emblems })}
              />
            ))}
          </div>
        )}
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
      <CreateOwnerDialog target={creating} onClose={() => setCreating(null)} />
      <GroupSheet
        key={checking ? clusterKey(checking) : "none"}
        cluster={checking}
        datasetIds={datasetIds}
        onClose={() => setChecking(null)}
        onOpen={setViewing}
        onCreate={(emblems) => setCreating({ emblems })}
      />
    </div>
  );
}

/** What the vision model read in a group's images, and whose it thinks they are. */
function readText(emblems: Emblem[]) {
  const wordmark = emblems.find((emblem) => emblem.wordmark)?.wordmark;
  const suggestedOwner = emblems.find((emblem) => emblem.suggestedOwner)?.suggestedOwner;
  const looksLike = suggestedOwner && suggestedOwner.toLowerCase() !== wordmark?.toLowerCase() ? suggestedOwner : null;
  return { wordmark, suggestedOwner, looksLike };
}

/** One look-alike group's images beside the list: tick the ones a decision applies to, or separate them. */
function GroupSheet({
  cluster,
  datasetIds,
  onClose,
  onOpen,
  onCreate,
}: {
  cluster: EmblemCluster | null;
  datasetIds: string[];
  onClose: () => void;
  onOpen: (emblem: Emblem) => void;
  onCreate: (emblems: Emblem[]) => void;
}) {
  const [tickedIds, setTickedIds] = useState(() => new Set(cluster?.emblems.map((emblem) => emblem.id) ?? []));
  const assign = useAssignEmblems(onClose);
  const reject = useRejectEmblems(onClose);
  const separate = useSeparateEmblems(onClose);
  const isBusy = assign.isPending || reject.isPending || separate.isPending;
  const chosen = cluster?.emblems.filter((emblem) => tickedIds.has(emblem.id)) ?? [];
  const chosenIds = chosen.map((emblem) => emblem.id);
  const isPartial = chosen.length > 0 && chosen.length < (cluster?.emblems.length ?? 0);
  const { wordmark, suggestedOwner, looksLike } = readText(cluster?.emblems ?? []);

  return (
    <Sheet modal={false} open={!!cluster} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        hasOverlay={false}
        onInteractOutside={(event) => event.preventDefault()}
        className="gap-0 overflow-hidden p-0 shadow-2xl data-[side=right]:sm:max-w-lg"
      >
        {cluster && (
          <div className="flex h-full flex-col">
            <SheetHeader className="border-b border-border p-4">
              <SheetTitle className="pr-6">{cluster.emblems.length.toLocaleString()} look-alike images</SheetTitle>
              <SheetDescription>
                Seen in {cluster.documentCount.toLocaleString()} document{cluster.documentCount === 1 ? "" : "s"}.
                Decisions apply to the ticked images. Tick the ones that aren’t the same logo and separate them.
              </SheetDescription>
            </SheetHeader>
            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
              {(wordmark || looksLike) && (
                <p className="flex items-center gap-1 text-xs text-annotation">
                  <Sparkles size={12} className="shrink-0" />
                  {wordmark && <>Reads “{wordmark}”</>}
                  {wordmark && looksLike && " · "}
                  {looksLike && (
                    <>
                      {wordmark ? "looks like" : "Looks like"} {looksLike}
                    </>
                  )}
                </p>
              )}
              <EmblemGroupGrid
                emblems={cluster.emblems}
                selectedIds={tickedIds}
                onSelectedIdsChange={setTickedIds}
                onOpen={onOpen}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-border p-4">
              <OwnerPicker
                datasetIds={datasetIds}
                initialQuery={suggestedOwner ?? wordmark ?? ""}
                disabled={isBusy || chosen.length === 0}
                onSelect={(entityId, entityName) => assign.mutate({ emblemIds: chosenIds, entityId, entityName })}
                className="w-48"
              />
              <Button
                variant="outline"
                size="sm"
                disabled={isBusy || chosen.length === 0}
                onClick={() => {
                  onCreate(chosen);
                  onClose();
                }}
                className="h-8 gap-1.5 text-xs"
              >
                <Building2 size={13} /> Create organization
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={isBusy || chosen.length === 0}
                onClick={() => reject.mutate(chosenIds)}
                className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              >
                <Ban size={13} /> Not an emblem
              </Button>
              {isPartial && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={isBusy}
                  onClick={() => separate.mutate(chosen)}
                  title="These aren't the same logo as the rest: move the ticked images into a group of their own"
                  className="h-8 gap-1.5 text-xs"
                >
                  <Split size={13} /> Separate {chosen.length}
                </Button>
              )}
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

function ClusterRow({
  cluster,
  datasetIds,
  isChecking,
  onOpen,
  onCheck,
  onCreate,
}: {
  cluster: EmblemCluster;
  datasetIds: string[];
  isChecking: boolean;
  onOpen: (emblem: Emblem) => void;
  /** Open the group's images beside the list, to separate or decide on some of them. */
  onCheck: () => void;
  onCreate: () => void;
}) {
  const emblemIds = cluster.emblems.map((emblem) => emblem.id);
  const { wordmark, suggestedOwner, looksLike } = readText(cluster.emblems);
  const assign = useAssignEmblems();
  const reject = useRejectEmblems();
  const hidden = cluster.emblems.length - STRIP_SIZE;
  const isGroup = cluster.emblems.length > 1;

  return (
    <div
      className={cn(
        "flex items-center gap-4 rounded-xl border border-border bg-muted/40 p-3",
        isChecking && "border-primary ring-2 ring-primary/40"
      )}
    >
      {/* fixed width (3 wide tiles + "+N more") so the text lines up down the page */}
      <div className="flex w-92 shrink-0 items-center gap-2">
        {cluster.emblems.slice(0, STRIP_SIZE).map((emblem) => (
          <EmblemImage
            key={emblem.id}
            emblem={emblem}
            onOpen={() => onOpen(emblem)}
            className="h-16 w-24 rounded-lg border border-border/60 hover:border-primary/40"
          />
        ))}
        {hidden > 0 && (
          <button
            type="button"
            onClick={onCheck}
            className="rounded px-1 text-xs tabular-nums text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            +{hidden} more
          </button>
        )}
      </div>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="truncate text-sm font-medium text-foreground">
          Seen in {cluster.documentCount.toLocaleString()} document{cluster.documentCount === 1 ? "" : "s"}
          <span className="font-normal text-muted-foreground">
            {" · "}
            {!isGroup && "1 image"}
          </span>
          {isGroup && (
            <button
              type="button"
              onClick={onCheck}
              title="See every image, separate any that aren't the same logo, or decide on some of them"
              className="font-normal text-primary hover:underline"
            >
              {cluster.emblems.length.toLocaleString()} look-alike images
            </button>
          )}
        </p>
        {(wordmark || looksLike) && (
          <button
            type="button"
            onClick={() => cluster.emblems[0] && onOpen(cluster.emblems[0])}
            className="flex max-w-full items-center gap-1 text-left text-xs text-annotation hover:underline"
            title="What the vision model read in the mark, and whose it thinks the mark is — open the file it was found in"
          >
            <Sparkles size={12} className="shrink-0" />
            <span className="truncate">
              {wordmark && <>Reads “{wordmark}”</>}
              {wordmark && looksLike && " · "}
              {looksLike && (
                <>
                  {wordmark ? "looks like" : "Looks like"} {looksLike}
                </>
              )}
            </span>
          </button>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <OwnerPicker
          datasetIds={datasetIds}
          initialQuery={suggestedOwner ?? wordmark ?? ""}
          disabled={assign.isPending}
          onSelect={(entityId, entityName) => assign.mutate({ emblemIds, entityId, entityName })}
          className="w-52"
        />
        <Button variant="outline" size="sm" onClick={onCreate} className="h-8 gap-1.5 text-xs">
          <Building2 size={13} /> Create organization
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={reject.isPending}
          onClick={() => reject.mutate(emblemIds)}
          className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
        >
          <Ban size={13} /> Not an emblem
        </Button>
      </div>
    </div>
  );
}
