"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { PageFooterSlot } from "@/components/page-footer-bar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { SignalGlossaryButton } from "@/features/entities/components/resolution-signal-glossary";
import { EntityBrowser } from "@/features/entities/components/entity-browser";
import { MergeEntitiesButton } from "@/features/entities/components/merge-entities-button";
import { entitiesService } from "@/features/entities/api";
import type { EntityFilters } from "@/features/entities/components/entity-search-filters";
import {
  EntityVerifyList,
  VERIFY_DEFAULTS,
  type VerifyFilters,
  verifyListParams,
} from "@/features/entities/components/entity-verify-list";
import {
  NameResolutionQueue,
  RESOLVE_DEFAULTS,
  type ResolveFilters,
  resolveQueueParams,
} from "@/features/entities/components/name-resolution-queue";
import { useEntityBreakdown, useEntityList } from "@/features/entities/hooks/use-entities";
import { useUnresolvedNameGroups } from "@/features/entities/hooks/use-mentions";
import { formatCompactNumber } from "@/lib/utils";
import {
  ClipboardCheck,
  Database,
  GitMerge,
  HelpCircle,
  IdCard,
  Info,
  Network,
  Share2,
  Table2,
  PenLine,
} from "lucide-react";
import { useQueries } from "@tanstack/react-query";
import Link from "next/link";
import { readHandoff } from "@/features/global-search/handoff";
import { use, useState } from "react";
import { IdentityDocumentsQueue } from "@/features/identity-documents/components/identity-documents-queue";
import { EmailSignaturesQueue } from "@/features/email-signatures/components/email-signatures-queue";
import { entityLabel } from "@/features/entities/lib/entity-label";

type EntitiesSearchParams = Partial<Record<"datasetId" | "entityType" | "selectorType" | "selectorSubtype", string>>;

export default function EntitiesPage({ searchParams }: { searchParams: Promise<EntitiesSearchParams> }) {
  // A deep link from the dataset breakdown (?datasetId=&entityType=&selectorType=&selectorSubtype=)
  // seeds the initial view; after mount it behaves like any other filter (not URL-synced).
  // Read from the page prop (not useSearchParams): the page renders on request with them, no Suspense.
  const initialParams = use(searchParams);
  // "See all" from global search: its query and dataset, not URL-synced.
  const [handoff] = useState(() => readHandoff("entities"));
  const linkedDatasetId = initialParams.datasetId;
  const { datasetIds, setDatasetIds } = useDatasetScope(linkedDatasetId ? [linkedDatasetId] : handoff?.datasetIds);
  const [initialFilters] = useState<EntityFilters>(() => {
    const f: EntityFilters = {};
    const { entityType: et, selectorType: st, selectorSubtype: ss } = initialParams;
    if (et) f.entityType = et as EntityFilters["entityType"];
    if (st) f.selectorType = st as EntityFilters["selectorType"];
    if (ss) f.selectorSubtype = ss as EntityFilters["selectorSubtype"];
    return f;
  });
  const [tab, setTab] = useState<EntityTab>("table");
  const [checkDiscoverable, setCheckDiscoverable] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [resolveFocus, setResolveFocus] = useState<{
    id: string;
    name: string;
  } | null>(null);

  // the tab counts follow each list's filters (the defaults show the names with the most evidence)
  const [verifyFilters, setVerifyFilters] = useState<VerifyFilters>(VERIFY_DEFAULTS);
  const [resolveFilters, setResolveFilters] = useState<ResolveFilters>(RESOLVE_DEFAULTS);
  const unresolved = useUnresolvedNameGroups({ datasetIds, ...resolveQueueParams(resolveFilters), page: 1 });
  const resolveCount = unresolved.data?.total ?? 0;
  const autoCreated = useEntityList({
    datasetIds,
    ...verifyListParams(verifyFilters),
    limit: 1,
    page: 1,
  });
  const verifyCount = autoCreated.data?.total ?? 0;
  const breakdown = useEntityBreakdown(datasetIds);
  const total = (breakdown.data?.byEntityType ?? []).reduce((sum, item) => sum + item.count, 0);

  return (
    <div className="relative flex h-full flex-col">
      <PageFooterSlot>
        <div className="mx-auto flex min-h-0 w-full max-w-400 flex-1 flex-col px-6 pt-5">
          <PageHeader
            eyebrow="Entities"
            value={
              datasetIds.length === 0
                ? "No dataset selected"
                : breakdown.data
                  ? `${total.toLocaleString()} ${total === 1 ? "entity" : "entities"}`
                  : undefined
            }
            icon={<Network size={13} className="text-primary/70" />}
            actions={
              <DatasetSelect
                datasetIds={datasetIds}
                discoverableCheck={{ isOn: checkDiscoverable, onChange: setCheckDiscoverable }}
                onChange={(ids) => {
                  setDatasetIds(ids);
                  setPicked(new Set());
                }}
              />
            }
          />

          {datasetIds.length === 0 ? (
            <EmptyState
              className="mt-6"
              icon={Database}
              title="Choose datasets"
              body="Entities, mentions, and the relationship graph are scoped to the datasets you pick. Choose one or more from the selector in the top bar to start exploring."
            />
          ) : (
            <div className="mt-4 flex min-h-0 flex-1 flex-col">
              <Tabs value={tab} onValueChange={(v) => setTab(v as EntityTab)} className="min-h-0 flex-1 gap-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <TabsList className="h-9">
                    <TabsTrigger value="table" className="gap-1.5 px-3 text-xs">
                      <Table2 size={13} />
                      Entities
                    </TabsTrigger>
                    <TabsTrigger value="verify" className="gap-1.5 px-3 text-xs">
                      <ClipboardCheck size={13} />
                      Verify
                      {verifyCount > 0 && (
                        <Badge className="h-4 min-w-4 bg-foreground/10 px-1.5 text-[11px] font-medium tabular-nums text-foreground">
                          {formatCompactNumber(verifyCount)}
                        </Badge>
                      )}
                    </TabsTrigger>
                    <TabsTrigger value="emailSignatures" className="gap-1.5 px-3 text-xs">
                      <PenLine size={13} />
                      Email signatures
                    </TabsTrigger>
                    <TabsTrigger value="identityDocuments" className="gap-1.5 px-3 text-xs">
                      <IdCard size={13} />
                      Identity documents
                    </TabsTrigger>
                    <TabsTrigger value="resolve" className="gap-1.5 px-3 text-xs">
                      <GitMerge size={13} />
                      Resolve
                      {resolveCount > 0 && (
                        <Badge className="h-4 min-w-4 bg-foreground/10 px-1.5 text-[11px] font-medium tabular-nums text-foreground">
                          {formatCompactNumber(resolveCount)}
                        </Badge>
                      )}
                    </TabsTrigger>
                  </TabsList>
                  <div className="flex items-center gap-3">
                    <TabExplainer tab={tab} />
                    {(tab === "verify" || tab === "resolve") && <SignalGlossaryButton />}
                    <Link
                      href="/entities/resolution-guide"
                      className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                    >
                      <HelpCircle size={12} />
                      How resolution works
                    </Link>
                  </div>
                </div>

                <TabsContent value="table" className={TAB_PANEL}>
                  <EntityBrowser
                    key={datasetIds.join(",")}
                    datasetIds={datasetIds}
                    initialQuery={handoff?.query ?? ""}
                    initialFilters={initialFilters}
                    checkDiscoverable={checkDiscoverable}
                    header={<PickedBar picked={picked} datasetIds={datasetIds} onClear={() => setPicked(new Set())} />}
                    selectedIds={picked}
                    onSelectionChange={setPicked}
                    onOpenResolve={(e) => {
                      setResolveFocus({ id: e.id, name: entityLabel(e.displayName) });
                      setTab("resolve");
                    }}
                  />
                </TabsContent>

                <TabsContent value="verify" className={TAB_PANEL}>
                  <EntityVerifyList
                    datasetIds={datasetIds}
                    filters={verifyFilters}
                    onFiltersChange={setVerifyFilters}
                  />
                </TabsContent>

                <TabsContent value="emailSignatures" className={TAB_PANEL}>
                  <EmailSignaturesQueue datasetIds={datasetIds} />
                </TabsContent>

                <TabsContent value="identityDocuments" className={TAB_PANEL}>
                  <IdentityDocumentsQueue datasetIds={datasetIds} />
                </TabsContent>

                <TabsContent value="resolve" className={TAB_PANEL}>
                  <NameResolutionQueue
                    key={resolveFocus?.id ?? "all"}
                    datasetIds={datasetIds}
                    filters={resolveFilters}
                    onFiltersChange={setResolveFilters}
                    focus={resolveFocus}
                    onClearFocus={() => setResolveFocus(null)}
                  />
                </TabsContent>
              </Tabs>
            </div>
          )}
        </div>
      </PageFooterSlot>
    </div>
  );
}

/** Each tab fills the space under the tab row; its list fits that and its pager goes in the page's footer bar. */
const TAB_PANEL = "flex min-h-0 flex-col";

function PickedBar({
  picked,
  datasetIds,
  onClear,
}: {
  picked: ReadonlySet<string>;
  datasetIds: string[];
  onClear: () => void;
}) {
  // the picks can span pages, so the bar loads each picked entity (usually a handful; cached per entity)
  const entities = useQueries({
    queries: [...picked].map((id) => ({
      queryKey: ["entities", id],
      queryFn: () => entitiesService.getById(id),
      staleTime: 30_000,
    })),
    combine: (results) => results.flatMap((r) => (r.data ? [r.data] : [])),
  });
  if (picked.size === 0) return null;
  return (
    <div className="fixed bottom-24 left-1/2 z-40 flex -translate-x-1/2 items-center gap-3 rounded-xl border border-primary/40 bg-card px-4 py-2.5 text-xs shadow-lg">
      <span className="font-medium text-foreground">{picked.size.toLocaleString()} picked</span>
      {picked.size > 1 && (
        <MergeEntitiesButton
          entities={entities}
          datasetIds={datasetIds}
          disabled={entities.length < picked.size}
          onDone={onClear}
        />
      )}
      <Button asChild size="sm" className="h-7 gap-1.5 text-xs">
        <Link href={`/graph?seed=${[...picked].join(",")}`}>
          <Share2 size={13} /> Open in graph
        </Link>
      </Button>
      <Button variant="ghost" size="sm" onClick={onClear} className="h-7 text-xs text-muted-foreground">
        Clear
      </Button>
    </div>
  );
}

type EntityTab = "table" | "verify" | "emailSignatures" | "identityDocuments" | "resolve";

const TAB_EXPLAINERS: Record<EntityTab, { question: string; body: string }> = {
  table: {
    question: "What do we know?",
    body: "Every entity — one record per real person, organization, location or identifier — ranked by its mentions. “to resolve” (gold icon) means name groups have a pending resolution to it; ⊘ marks one invalid.",
  },
  verify: {
    question: "Are these entities real?",
    body: "Entities the resolver auto-created for names that matched nothing. Verify the big ones (keep, rename, or merge a duplicate) before resolving more names to them.",
  },
  emailSignatures: {
    question: "Who works where?",
    body: "Emails whose sender’s email signature was read: the person, their organization and units, role, address and contact details, and the relationships proposed between them. Fix the labels in the text, then accept, correct or reject each relationship — or add one it missed.",
  },
  identityDocuments: {
    question: "Whose documents are these?",
    body: "Passports, identity cards, visas and driving licences read from the datasets’ images and PDFs. Amber values were read by machine — the MRZ (with its check digits) or the model reading the printed page. Correct a field and the next resolution matches the corrected name, number and date of birth; mark a false find “not an identity document”.",
  },
  resolve: {
    question: "Which entity is this name?",
    body: "Each card is a name group — every unresolved mention of one name. Accept or reject a suggested resolution, resolve it to another entity, create a new entity, or mark it not an entity. The decision applies to all of its mentions.",
  },
};

function TabExplainer({ tab }: { tab: EntityTab }) {
  const { question, body } = TAB_EXPLAINERS[tab];
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={question}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <Info size={12} />
          {question}
        </button>
      </TooltipTrigger>
      <TooltipContent align="end" className="max-w-72 text-xs leading-relaxed">
        {body}
      </TooltipContent>
    </Tooltip>
  );
}
