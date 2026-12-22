"use client";

import { EmptyState } from "@/components/empty-state";
import { PageFooterSlot } from "@/components/page-footer-bar";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { EmblemAssigned, type AssignedFilters } from "@/features/emblems/components/emblem-assigned";
import { EmblemSuggestions } from "@/features/emblems/components/emblem-suggestions";
import { EmblemUnidentified } from "@/features/emblems/components/emblem-unidentified";
import { useEmblemSuggestions, useUnidentifiedEmblems } from "@/features/emblems/hooks/use-emblems";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";
import { formatCompactNumber } from "@/lib/utils";
import { ChevronRight, Database, HelpCircle, Shield, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

type EmblemTab = "suggestions" | "unidentified" | "assigned";

const TAB_PANEL = "flex min-h-0 flex-col";

function CountBadge({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <Badge className="h-4 min-w-4 bg-foreground/10 px-1.5 text-[11px] font-medium tabular-nums text-foreground">
      {formatCompactNumber(count)}
    </Badge>
  );
}

export default function EmblemsPage({ searchParams }: { searchParams: PageSearchParams }) {
  // ?entityId= (an owner's "See all") opens the Assigned tab filtered to that owner
  const linkedEntityId = usePageSearchParams(searchParams).get("entityId") ?? undefined;
  const { datasetIds, setDatasetIds } = useDatasetScope();
  const [tab, setTab] = useState<EmblemTab>(linkedEntityId ? "assigned" : "suggestions");
  const [assignedFilters, setAssignedFilters] = useState<AssignedFilters>({
    view: "assigned",
    entityId: linkedEntityId,
  });
  const pending = useEmblemSuggestions({ datasets: datasetIds, page: 1, limit: 1 }, datasetIds.length > 0);
  const unidentified = useUnidentifiedEmblems({ datasets: datasetIds, page: 1, limit: 1 }, datasetIds.length > 0);

  return (
    <div className="relative flex h-full flex-col">
      <PageFooterSlot>
        <div className="mx-auto flex min-h-0 w-full max-w-400 flex-1 flex-col px-6 pt-5">
          <PageHeader actions={<DatasetSelect datasetIds={datasetIds} onChange={setDatasetIds} />}>
            <div className="flex min-w-0 flex-col leading-tight">
              <h1 className="flex items-center gap-1 truncate text-sm font-semibold text-foreground">
                <Link href="/organizations" className="font-medium text-muted-foreground hover:text-primary">
                  Organizations
                </Link>
                <ChevronRight size={13} className="shrink-0 text-muted-foreground" />
                Emblems
              </h1>
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Shield size={12} className="shrink-0" />
                {datasetIds.length === 0 ? "No dataset selected" : "Logos, crests, seals and flags"}
              </span>
            </div>
          </PageHeader>
          {datasetIds.length === 0 ? (
            <EmptyState
              className="mt-6"
              icon={Database}
              title="Choose datasets"
              body="Emblems are scoped to the datasets you pick. Choose one or more from the selector in the top bar."
            />
          ) : (
            <Tabs
              value={tab}
              onValueChange={(value) => setTab(value as EmblemTab)}
              className="mt-4 min-h-0 flex-1 gap-4"
            >
              <TabsList className="h-9">
                <TabsTrigger value="suggestions" className="gap-1.5 px-3 text-xs">
                  <Sparkles size={13} />
                  Suggestions
                  <CountBadge count={pending.data?.total ?? 0} />
                </TabsTrigger>
                <TabsTrigger value="unidentified" className="gap-1.5 px-3 text-xs">
                  <HelpCircle size={13} />
                  Unidentified
                  <CountBadge count={unidentified.data?.total ?? 0} />
                </TabsTrigger>
                <TabsTrigger value="assigned" className="gap-1.5 px-3 text-xs">
                  <Shield size={13} />
                  Assigned
                </TabsTrigger>
              </TabsList>
              <TabsContent value="suggestions" className={TAB_PANEL}>
                <EmblemSuggestions datasetIds={datasetIds} />
              </TabsContent>
              <TabsContent value="unidentified" className={TAB_PANEL}>
                <EmblemUnidentified datasetIds={datasetIds} />
              </TabsContent>
              <TabsContent value="assigned" className={TAB_PANEL}>
                <EmblemAssigned
                  datasetIds={datasetIds}
                  filters={assignedFilters}
                  onFiltersChange={setAssignedFilters}
                />
              </TabsContent>
            </Tabs>
          )}
        </div>
      </PageFooterSlot>
    </div>
  );
}
