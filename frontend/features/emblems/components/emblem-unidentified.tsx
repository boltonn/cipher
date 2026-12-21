"use client";

import { EmptyState } from "@/components/empty-state";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { PageError } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { CreateOwnerDialog, type CreateOwnerTarget } from "@/features/emblems/components/create-owner-dialog";
import { EmblemFileViewer, EmblemImage } from "@/features/emblems/components/emblem-image";
import { OwnerPicker } from "@/features/emblems/components/owner-picker";
import { useAssignEmblems, useRejectEmblems, useUnidentifiedEmblems } from "@/features/emblems/hooks/use-emblems";
import type { Emblem, EmblemCluster } from "@/features/emblems/types";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { Ban, Building2, HelpCircle, ScanText, Sparkles } from "lucide-react";
import { useState } from "react";

/** Members of a cluster shown as thumbnails; the rest are counted. */
const STRIP_SIZE = 5;

/** Look-alike unassigned emblems, one card per mark, most-seen first: name the owner or dismiss the mark. */
export function EmblemUnidentified({ datasetIds }: { datasetIds: string[] }) {
  // an 80px thumbnail strip in 1rem padding
  const [fitRef, fit] = useFitPage({ itemHeight: 114, gap: 12 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useUnidentifiedEmblems(
    { datasets: datasetIds, page, limit: Math.min(fit.pageSize ?? 0, 100) },
    fit.pageSize !== undefined
  );
  const clusters = data?.data ?? [];
  const [viewing, setViewing] = useState<Emblem | null>(null);
  const [creating, setCreating] = useState<CreateOwnerTarget | null>(null);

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
            body="Emblems found by `find-emblems` that have no owner yet appear here, look-alikes grouped together."
          />
        ) : (
          <div className="flex flex-col gap-3">
            {clusters.map((cluster) => (
              <ClusterRow
                key={cluster.emblems[0]?.id}
                cluster={cluster}
                datasetIds={datasetIds}
                onOpen={setViewing}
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
    </div>
  );
}

function ClusterRow({
  cluster,
  datasetIds,
  onOpen,
  onCreate,
}: {
  cluster: EmblemCluster;
  datasetIds: string[];
  onOpen: (emblem: Emblem) => void;
  onCreate: () => void;
}) {
  const emblemIds = cluster.emblems.map((emblem) => emblem.id);
  const wordmark = cluster.emblems.find((emblem) => emblem.wordmark)?.wordmark;
  const suggestedOwner = cluster.emblems.find((emblem) => emblem.suggestedOwner)?.suggestedOwner;
  const assign = useAssignEmblems();
  const reject = useRejectEmblems();
  const hidden = cluster.emblems.length - STRIP_SIZE;

  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-border bg-muted/40 p-4">
      <div className="flex items-center gap-2">
        {cluster.emblems.slice(0, STRIP_SIZE).map((emblem) => (
          <EmblemImage
            key={emblem.id}
            emblem={emblem}
            onOpen={() => onOpen(emblem)}
            className="h-20 w-20 rounded-lg border border-border/60 hover:border-primary/40"
          />
        ))}
        {hidden > 0 && <span className="px-1 text-xs tabular-nums text-muted-foreground">+{hidden} more</span>}
      </div>
      <div className="min-w-48 flex-1 space-y-1">
        <p className="text-sm font-medium text-foreground">
          Seen in {cluster.documentCount.toLocaleString()} document{cluster.documentCount === 1 ? "" : "s"}
        </p>
        <p className="text-xs text-muted-foreground">
          {cluster.emblems.length.toLocaleString()} look-alike image{cluster.emblems.length === 1 ? "" : "s"}
        </p>
        {suggestedOwner && (
          <p className="flex items-center gap-1 text-xs text-annotation" title="The model's guess at its owner">
            <Sparkles size={12} className="shrink-0" />
            <span className="truncate">Looks like: {suggestedOwner}</span>
          </p>
        )}
        {wordmark && (
          <p className="flex items-center gap-1 text-xs text-annotation" title="Words written in the mark">
            <ScanText size={12} className="shrink-0" />
            <span className="truncate">{wordmark}</span>
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {/* the box starts with the name read in the mark: a search to pick from, not a choice made */}
        <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          Assign to
          <OwnerPicker
            datasetIds={datasetIds}
            initialQuery={suggestedOwner ?? wordmark ?? ""}
            disabled={assign.isPending}
            onSelect={(entityId, entityName) => assign.mutate({ emblemIds, entityId, entityName })}
            className="w-52"
          />
        </label>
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
