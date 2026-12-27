"use client";

import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { EntityDatasets } from "@/features/datasets/components/entity-datasets";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import type { DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import { PageHeader } from "@/components/page-header";
import { PageError } from "@/components/page-loading";
import { Skeleton } from "@/components/ui/skeleton";
import { AliasChips } from "@/features/entities/components/alias-chips";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Switch } from "@/components/ui/switch";
import { ChangeTypeButton } from "@/features/entities/components/change-type-menu";
import { CommentSection } from "@/features/comments/components/comment-section";
import { EntityAvatar } from "@/features/entities/components/entity-avatar";
import { EntityEmblems } from "@/features/emblems/components/entity-emblems";
import { EntityCounts, mentionTotal } from "@/features/entities/components/entity-counts";
import { EntitySourcesSection } from "@/features/entities/components/entity-sources";
import { EditEntityDialog } from "@/features/entities/components/edit-entity-dialog";
import { EntityGraph } from "@/features/entities/components/entity-graph";
import { EntityMergePanel } from "@/features/entities/components/entity-merge-list";
import { EntityNamesPanel } from "@/features/entities/components/entity-names-panel";
import { EntityRelationships } from "@/features/entities/components/entity-relationships";
import { EntitySelectorProposals } from "@/features/entities/components/entity-selector-proposals";
import { EntitySelectorsPanel } from "@/features/entities/components/entity-selectors-panel";
import { InvalidateEntityDialog } from "@/features/entities/components/invalidate-entity-dialog";
import { Section } from "@/features/entities/components/section";
import { useEntityProfile, useEntityRelatedPage } from "@/features/entities/hooks/use-entities";
import type { RelationshipType } from "@/features/entities/types";
import { below, indexTree, OrgChart, pathTo, type OrgChartEdits } from "@/features/organizations/components/org-chart";
import { useCountryName } from "@/features/locations/components/country-select";
import { OrganizationPeopleTable } from "@/features/organizations/components/organization-people-table";
import { RelationshipFilter } from "@/features/organizations/components/relationship-filter";
import { OrganizationSuggestions } from "@/features/organizations/components/organization-suggestions";
import {
  useAddSubUnits,
  useMovePeople,
  useOrganizationPeople,
  useOrganizationTree,
  useRemoveParent,
} from "@/features/organizations/hooks/use-organization";
import { useMergeEntities } from "@/features/entities/hooks/use-entity-matches";
import { toast } from "sonner";
import type {
  OrganizationPeopleParameters,
  OrganizationPeopleSortKey,
  RelationshipSource,
} from "@/features/organizations/types";
import { cn } from "@/lib/utils";
import {
  BadgeCheck,
  Users,
  Ban,
  Building2,
  ChevronRight,
  Ellipsis,
  Fingerprint,
  Network,
  Pencil,
  Tags,
  Waypoints,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useMemo, useState } from "react";
import { EntityTags } from "@/features/tags/components/entity-tags";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { soleDatasetId } from "@/features/search/links";

/** The table's per-column filters, in the backend's people-parameters shape. */
function toPeopleFilters(filters: DataTableFilters): Partial<OrganizationPeopleParameters> {
  const list = <T,>(key: string) => {
    const value = filters[key] as T[] | undefined;
    return value?.length ? value : undefined;
  };
  return {
    query: (filters.displayName as string) || undefined,
    role: (filters.role as string) || undefined,
    unit: (filters.unit as string) || undefined,
    relationshipTypes: list<RelationshipType>("relationshipType"),
    sources: list<RelationshipSource>("source"),
  };
}

type PeopleView = Omit<OrganizationPeopleParameters, "query" | "role" | "unit" | "relationshipTypes" | "sources">;

const DEFAULT_VIEW: PeopleView = {
  includeSubUnits: true,
  page: 1,
  limit: 50,
  sortBy: "displayName",
  sortOrder: "asc",
};

export default function OrganizationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { data: profile } = useEntityProfile(id);
  const { data: relationshipsPage } = useEntityRelatedPage(id, { page: 1, limit: 1, excludeEntityType: "selector" });
  const countryName = useCountryName();
  const [isEditOpen, setEditOpen] = useState(false);
  const [isInvalidateOpen, setInvalidateOpen] = useState(false);
  const scope = useDatasetScope();
  const { datasetIds } = scope;
  const { data: tree, isPending, isError, refetch } = useOrganizationTree(id, datasetIds, !scope.isPending);
  const index = useMemo(() => (tree ? indexTree(tree) : undefined), [tree]);

  const [selectedId, setSelectedId] = useState(id);
  const [view, setView] = useState<PeopleView>(DEFAULT_VIEW);
  const [filters, setFilters] = useState<DataTableFilters>({});
  // the evidence sections below the chart follow the selected organization, like the People table
  const { data: focusProfile } = useEntityProfile(selectedId);
  const { data: focusRelationships } = useEntityRelatedPage(selectedId, {
    page: 1,
    limit: 1,
    excludeEntityType: "selector",
  });
  const people = useOrganizationPeople(scope.isPending ? undefined : selectedId, {
    ...view,
    ...toPeopleFilters(filters),
    datasetIds,
  });

  const update = (patch: Partial<PeopleView>) => setView((prev) => ({ ...prev, page: 1, ...patch }));
  const select = (unitId: string) => {
    setSelectedId(unitId);
    update({});
  };
  const addSubUnits = useAddSubUnits();
  const removeParent = useRemoveParent();
  const mergeEntities = useMergeEntities();
  const movePeople = useMovePeople();
  const moveLinks = (relationshipIds: string[], organizationId: string) =>
    movePeople.mutate(
      { organizationId, relationshipIds },
      {
        onSuccess: ({ moved, skipped }) =>
          skipped.length
            ? toast.warning(`Moved ${moved}; ${skipped.length} couldn’t move: ${skipped[0].reason}`)
            : toast.success(`Moved ${moved === 1 ? "1 person" : `${moved} people`} to ${nodeName(organizationId)}`),
      }
    );
  const edits: OrgChartEdits = {
    isPending: addSubUnits.isPending || removeParent.isPending || mergeEntities.isPending || movePeople.isPending,
    onMovePeople: moveLinks,
    onMove: (unitIds, parentId) =>
      addSubUnits.mutate(
        { parentId, unitIds },
        {
          onSuccess: ({ moved, skipped }) =>
            skipped.length
              ? toast.warning(`Moved ${moved}; ${skipped.length} couldn’t move: ${skipped[0].reason}`)
              : toast.success(
                  `Made ${moved === 1 ? "1 organization" : `${moved} organizations`} a sub-organization of ${nodeName(parentId)}`
                ),
        }
      ),
    onMerge: (sourceIds, targetId) =>
      mergeEntities.mutate(
        { targetId, sourceIds },
        {
          onSuccess: () => {
            toast.success(`Merged into ${nodeName(targetId)}`);
            if (sourceIds.includes(id)) router.replace(`/organizations/${targetId}`);
            else if (sourceIds.includes(selectedId)) select(targetId);
          },
          onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn’t merge"),
        }
      ),
    onMakeTopLevel: async (unitIds) => {
      for (const unitId of unitIds) if (index?.byId.get(unitId)?.parentId) await removeParent.mutateAsync(unitId);
      if (unitIds.includes(selectedId)) select(id);
    },
  };
  const nodeName = (nodeId: string) => entityLabel(index?.byId.get(nodeId)?.entity.displayName ?? null);
  const changeDatasets = (ids: string[]) => {
    scope.setDatasetIds(ids);
    select(id);
  };

  if (isError) {
    return (
      <PageError
        className="mt-24"
        title="Couldn’t load this organization"
        body="Its hierarchy didn’t come back. This is usually temporary — try again."
        onRetry={() => refetch()}
      />
    );
  }
  if (isPending || !index) return <OrganizationPageSkeleton />;

  const root = index.byId.get(tree.rootId);
  const selected = index.byId.get(selectedId) ?? root;
  const path = pathTo(index, selectedId);
  const entity = profile?.entity;
  const facts = [countryName(profile?.detail?.country as string | undefined)].filter(
    (v): v is string => typeof v === "string" && v !== ""
  );
  const focus = selectedId === id ? profile : focusProfile;
  const focusEntity = focus?.entity;
  const focusRelationshipsTotal = selectedId === id ? relationshipsPage?.total : focusRelationships?.total;
  const textSearchHref =
    (focus?.mentionCounts.text ?? 0) + (focus?.mentionCounts.pattern ?? 0) > 0
      ? `/search/text?entityId=${selectedId}${soleDatasetId(focusEntity?.datasetIds) ? `&datasetId=${soleDatasetId(focusEntity?.datasetIds)}` : ""}`
      : null;
  const hasSubUnits = (index.children.get(selectedId)?.length ?? 0) > 0;
  const hasHierarchy = tree.nodes.length > 1;
  const memberTotal = index.subtreeMembers.get(tree.rootId) ?? 0;
  const isFiltered = Object.values(filters).some((value) => (Array.isArray(value) ? value.length > 0 : Boolean(value)));
  const hasNoPeople = people.data?.total === 0 && !isFiltered && !hasSubUnits;

  return (
    <div className="mx-auto max-w-400 px-6 pb-20 pt-5">
      <PageHeader
        eyebrow="Organization"
        actions={
          <>
            <DatasetSelect datasetIds={datasetIds} placeholder="All datasets" onChange={changeDatasets} />
            {selectedId !== id && (
              <Button asChild variant="outline" className="h-9 gap-2 text-xs">
                <Link href={`/organizations/${selectedId}`}>
                  <Building2 size={14} />
                  Open {selected?.entity.displayName ?? "this organization"}
                </Link>
              </Button>
            )}
            <Button
              variant="outline"
              onClick={() => setEditOpen(true)}
              disabled={!entity}
              className="h-9 gap-2 text-xs"
            >
              <Pencil size={14} />
              Edit
            </Button>
            {entity && (
              <ChangeTypeButton entity={entity} onDone={(entityId) => router.replace(`/entities/${entityId}`)} />
            )}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon" aria-label="More actions" disabled={!entity} className="h-9 w-9">
                  <Ellipsis size={14} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem variant="destructive" onSelect={() => setInvalidateOpen(true)}>
                  <Ban size={14} />
                  Mark invalid
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />

      {entity && (
        <>
          <div className="flex items-start gap-5 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
            <span className="flex h-16 w-16 shrink-0 items-center justify-center rounded-xl bg-muted/60 text-muted-foreground">
              <EntityAvatar
                entityId={id}
                entityType="organization"
                fallback={<Building2 size={28} />}
                className="h-14 w-14"
              />
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-3">
              <div>
                {root && root.entity.id !== id && (
                  <Link
                    href={`/organizations/${root.entity.id}`}
                    className="text-xs text-muted-foreground hover:text-primary"
                  >
                    Part of {entityLabel(root.entity.displayName)}
                  </Link>
                )}
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="text-2xl font-bold text-foreground">{entityLabel(entity.displayName)}</h1>
                  {entity.isVerified && (
                    <Badge className="h-6 gap-1.5 border-none bg-primary/10 px-2.5 text-xs text-primary">
                      <BadgeCheck size={14} /> Verified
                    </Badge>
                  )}
                  {facts.map((fact) => (
                    <span key={fact} className="text-sm text-muted-foreground first-letter:uppercase">
                      {fact}
                    </span>
                  ))}
                </div>
              </div>
              <EntityCounts
                counts={[
                  { label: "members", one: "member", value: memberTotal, href: "#people" },
                  ...(hasHierarchy
                    ? [
                        {
                          label: "sub-organizations",
                          one: "sub-organization",
                          value: below(index, id).size,
                          href: "#structure",
                        },
                      ]
                    : []),
                  { label: "mentions", one: "mention", value: mentionTotal(profile.mentionCounts), href: "#sources" },
                  {
                    label: "relationships",
                    one: "relationship",
                    value: relationshipsPage?.total,
                    href: "#relationships",
                  },
                  { label: "selectors", one: "selector", value: profile.selectorTotal, href: "#selectors" },
                ]}
              />
              {(entity.aliases?.length ?? 0) > 0 && <AliasChips aliases={entity.aliases ?? []} />}
              {entity.notes && <p className="text-sm leading-relaxed text-foreground">{entity.notes}</p>}
              <EntityDatasets entityId={entity.id} datasetIds={entity.datasetIds} />
              <EntityTags entityId={entity.id} tags={entity.tags} />
            </div>
          </div>
          <div className="mt-4 flex flex-col gap-3 empty:hidden">
            <EntityMergePanel entity={entity} />
            <EntitySelectorProposals entityId={id} entityName={entityLabel(entity.displayName)} />
          </div>
        </>
      )}

      <section id="structure" className="mt-6 scroll-mt-20 space-y-3 empty:hidden">
        {hasHierarchy && (
          <div className="rounded-xl border border-border bg-muted/20 p-4">
            <OrgChart tree={tree} index={index} selectedId={selectedId} onSelect={select} edits={edits} />
          </div>
        )}
        <OrganizationSuggestions kind="structure" unitId={selectedId} datasetIds={datasetIds} onSelectUnit={select} />
      </section>

      {hasNoPeople ? (
        <div className="mt-8 space-y-3">
          <Section
            id="people"
            title="People"
            icon={<Users size={14} className="text-primary" />}
            emptyText="None yet"
          />
          <OrganizationSuggestions kind="people" unitId={selectedId} datasetIds={datasetIds} onSelectUnit={select} />
        </div>
      ) : (
        <section id="people" className="mt-8 scroll-mt-20 space-y-3">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
              <Users size={14} className="text-primary" />
              <h2 className="text-[11px] font-semibold uppercase tracking-wide text-foreground">People</h2>
              {people.data ? (
                <span className="text-[11px] tabular-nums text-muted-foreground">
                  {people.data.total.toLocaleString()}
                </span>
              ) : (
                <Skeleton className="h-3 w-6" />
              )}
              {hasHierarchy && (
                <nav className="ml-2 flex min-w-0 flex-wrap items-center gap-1 text-xs text-muted-foreground">
                  {path.map((node, i) => (
                    <span key={node.entity.id} className="inline-flex items-center gap-1">
                      {i > 0 && <ChevronRight size={12} />}
                      <button
                        type="button"
                        onClick={() => select(node.entity.id)}
                        className={cn(
                          "hover:text-primary",
                          node.entity.id === selectedId && "font-semibold text-foreground"
                        )}
                      >
                        {entityLabel(node.entity.displayName)}
                      </button>
                    </span>
                  ))}
                </nav>
              )}
            </div>

            <RelationshipFilter
              value={(filters.relationshipType as RelationshipType[] | undefined) ?? []}
              onChange={(types) => {
                setFilters((prev) => ({ ...prev, relationshipType: types.length ? types : undefined }));
                update({});
              }}
            />

            {hasHierarchy && (
              <label
                className={cn("flex items-center gap-2 text-xs text-muted-foreground", !hasSubUnits && "opacity-50")}
              >
                Include sub-organizations
                <Switch
                  checked={view.includeSubUnits}
                  disabled={!hasSubUnits}
                  onCheckedChange={(includeSubUnits) => update({ includeSubUnits })}
                />
              </label>
            )}
          </div>

          <OrganizationSuggestions kind="people" unitId={selectedId} datasetIds={datasetIds} onSelectUnit={select} />

          {people.isError ? (
            <PageError
              title={`Couldn’t load people for ${selected?.entity.displayName ?? "this organization"}`}
              body="The request failed. This is usually temporary — try again."
              onRetry={() => people.refetch()}
            />
          ) : (
            <OrganizationPeopleTable
              chart={index}
              onMovePeople={moveLinks}
              rows={people.data?.data ?? []}
              total={people.data?.total ?? 0}
              page={view.page}
              limit={view.limit}
              sortBy={view.sortBy}
              sortOrder={view.sortOrder}
              filters={filters}
              isLoading={people.isFetching}
              onPageChange={(page) => setView((prev) => ({ ...prev, page }))}
              onLimitChange={(limit) => update({ limit })}
              onSortChange={(sortBy: string, sortOrder: DataTableSortOrder) =>
                update({ sortBy: sortBy as OrganizationPeopleSortKey, sortOrder })
              }
              onFilterChange={(key, value) => {
                setFilters((prev) => ({ ...prev, [key]: value }));
                update({});
              }}
              onSelectUnit={select}
            />
          )}
        </section>
      )}

      {entity && (
        <div className="mt-10 grid gap-10 xl:grid-cols-[minmax(0,1fr)_26rem]">
          {selectedId !== id && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-4 py-2.5 text-sm xl:col-span-2">
              <Building2 size={14} className="text-primary" />
              <span>
                Showing{" "}
                <span className="font-semibold">{selected?.entity.displayName ?? "the selected organization"}</span>,
                selected in the chart
              </span>
              <Button variant="ghost" size="sm" className="ml-auto h-7 text-xs" onClick={() => select(id)}>
                Back to {entityLabel(entity.displayName)}
              </Button>
            </div>
          )}
          <div className="flex min-w-0 flex-col gap-10">
            <EntityEmblems entityId={selectedId} />

            <Section id="names" title="Names in the evidence" icon={<Tags size={14} className="text-primary" />}>
              {focusEntity ? <EntityNamesPanel entity={focusEntity} /> : <Skeleton className="h-24 w-full" />}
            </Section>

            <EntitySourcesSection
              entityId={selectedId}
              from={`/organizations/${selectedId}`}
              textSearchHref={textSearchHref}
            />

            <Section
              id="relationships"
              title="Relationships"
              icon={<Waypoints size={14} className="text-primary" />}
              action={
                <Button
                  asChild
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1.5 text-xs font-medium text-primary hover:text-primary"
                >
                  <Link href={`/graph?seed=${selectedId}`}>
                    <Network size={13} /> Full graph
                  </Link>
                </Button>
              }
            >
              <div className="space-y-4">
                <EntityRelationships entityId={selectedId} excludeSelectors />
                {(focusRelationshipsTotal ?? 0) > 0 && <EntityGraph focusEntityId={selectedId} depth={1} compact />}
              </div>
            </Section>
          </div>

          {/* Side column: compact lists that stay short however much evidence there is. */}
          <aside className="flex min-w-0 flex-col gap-10">
            <Section id="selectors" title="Selectors" icon={<Fingerprint size={14} className="text-primary" />}>
              <EntitySelectorsPanel entityId={selectedId} />
            </Section>

            {/* CommentSection renders its own "Comments" header -- no Section
              wrapper, or the heading shows twice. */}
            <section id="comments" className="scroll-mt-20">
              <div className="rounded-2xl border border-border bg-muted/40 p-5 backdrop-blur-2xl">
                <CommentSection commentableType="entity" commentableId={selectedId} />
              </div>
            </section>
          </aside>

          <EditEntityDialog entity={entity} detail={profile.detail} isOpen={isEditOpen} onOpenChange={setEditOpen} />
          <InvalidateEntityDialog
            entity={entity}
            open={isInvalidateOpen}
            onOpenChange={setInvalidateOpen}
            onDone={() => router.push("/entities")}
          />
        </div>
      )}
    </div>
  );
}

function OrganizationPageSkeleton() {
  return (
    <div className="mx-auto max-w-400 px-6 pb-20 pt-5" aria-busy="true" aria-label="Loading organization">
      <Skeleton className="mb-6 h-9 w-40" />
      <div className="flex items-start gap-5 rounded-2xl border border-border bg-muted/40 p-6">
        <Skeleton className="h-16 w-16 rounded-xl" />
        <div className="flex flex-1 flex-col gap-3">
          <Skeleton className="h-7 w-64" />
          <Skeleton className="h-4 w-96" />
          <Skeleton className="h-5 w-72" />
        </div>
      </div>
      <Skeleton className="mt-8 h-64 w-full rounded-xl" />
    </div>
  );
}
