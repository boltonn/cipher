"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { FloatAboveFooter, PagedFooter } from "@/components/page-footer-bar";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SelectionBar } from "@/components/selection-bar";
import { Switch } from "@/components/ui/switch";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import type { EntitySearchParameters, EntitySortKey } from "@/features/entities/types";
import {
  OrganizationFilters,
  organizationFiltersActive,
  type OrganizationFilterValues,
} from "@/features/organizations/components/organization-filters";
import { MakeSubUnitsDialog } from "@/features/organizations/components/make-sub-units-dialog";
import { OrganizationsTable } from "@/features/organizations/components/organizations-table";
import { EmblemAvatar } from "@/features/emblems/components/entity-avatar";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { cn } from "@/lib/utils";
import {
  ArrowDownWideNarrow,
  BadgeCheck,
  Building2,
  Check,
  LayoutGrid,
  ListTree,
  Search,
  Shield,
  Table2,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { entityLabel } from "@/features/entities/lib/entity-label";

type OrganizationsView = "grid" | "table";

type OrganizationsParameters = Omit<EntitySearchParameters, "datasetIds" | "entityType" | "limit" | "page">;

const DEFAULT_PARAMS: OrganizationsParameters = {
  isTopLevel: true,
  sortBy: "mentionCount",
  sortOrder: "desc",
};

const SORTS: { value: EntitySortKey; label: string }[] = [
  { value: "relevance", label: "Best match" },
  { value: "mentionCount", label: "Most mentioned" },
  { value: "evidence", label: "Most evidence" },
  { value: "displayName", label: "Name" },
  { value: "dateUpdated", label: "Recently updated" },
];

const defaultOrder = (sortBy: EntitySortKey) => (sortBy === "displayName" ? "asc" : "desc");

export default function OrganizationsPage() {
  const scope = useDatasetScope();
  const { datasetIds } = scope;
  const [params, setParams] = useState<OrganizationsParameters>(DEFAULT_PARAMS);
  const [view, setView] = useLocalStorageState<OrganizationsView>("organizations:view", "grid");
  // table: 37px rows under a 40px header; cards: 66px tall
  const [fitRef, fit] = useFitPage(
    view === "table" ? { itemHeight: 37, reserved: 42 } : { minItemWidth: 280, itemHeight: 66, gap: 12 }
  );
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useEntityList(
    { ...params, datasetIds, entityType: "organization", limit: fit.pageSize ?? 0, page },
    !scope.isPending && fit.pageSize !== undefined
  );
  const organizations = data?.data ?? [];
  const total = data?.total ?? 0;
  const organizationIds = organizations.map((org) => org.id);
  const { data: avatars } = useEmblemAvatars(view === "grid" ? organizationIds : []);
  // selection is page-scoped: any change to the result set clears it
  const selection = useGridSelection();
  const [isSubUnitsOpen, setSubUnitsOpen] = useState(false);
  const selectedOrganizations = organizations.filter((org) => selection.selectedIds.has(org.id));

  const update = (patch: Partial<OrganizationsParameters>) => {
    setParams((prev) => ({ ...prev, ...patch }));
    setPage(1);
    selection.clear();
  };
  const filters: OrganizationFilterValues = {
    tags: params.tags,
    negativeTags: params.negativeTags,
    country: params.country,
    isVerified: params.isVerified,
  };
  const isFiltered = !!params.query || organizationFiltersActive(filters);
  const clearAll = () => {
    selection.clear();
    setPage(1);
    setParams((prev) => ({
      ...DEFAULT_PARAMS,
      isTopLevel: prev.isTopLevel,
      sortBy: prev.sortBy === "relevance" ? "mentionCount" : prev.sortBy,
      sortOrder: prev.sortBy === "relevance" ? "desc" : prev.sortOrder,
    }));
  };
  const changeSort = (sortBy: EntitySortKey) =>
    update({
      sortBy,
      sortOrder: params.sortBy === sortBy ? (params.sortOrder === "asc" ? "desc" : "asc") : defaultOrder(sortBy),
    });
  const sortLabel = SORTS.find((sort) => sort.value === params.sortBy)?.label;
  const noun = params.isTopLevel ? "top-level organization" : "organization";

  return (
    <div className="relative flex h-full flex-col">
      <div className="mx-auto flex min-h-0 w-full max-w-400 flex-1 flex-col px-6 pt-5">
        <PageHeader
          eyebrow="Organizations"
          value={`${total.toLocaleString()} ${noun}${total === 1 ? "" : "s"}`}
          actions={
            <>
              <Button asChild variant="outline" size="sm" className="h-9 gap-1.5">
                <Link
                  href="/organizations/emblems"
                  title="Logos, crests and seals found in the data, and whose they are"
                >
                  <Shield size={14} />
                  Emblems
                </Link>
              </Button>
              <DatasetSelect
                datasetIds={datasetIds}
                placeholder="All datasets"
                onChange={(ids) => {
                  scope.setDatasetIds(ids);
                  update({});
                }}
              />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={`Sort: ${sortLabel}`}
                    title={`Sort: ${sortLabel}`}
                    className="h-9 w-9 border-border bg-muted/40 text-muted-foreground hover:text-foreground"
                  >
                    <ArrowDownWideNarrow size={14} />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  <DropdownMenuLabel className="text-xs text-muted-foreground">Sort by</DropdownMenuLabel>
                  <DropdownMenuRadioGroup
                    value={params.sortBy}
                    onValueChange={(value) => {
                      const sortBy = value as EntitySortKey;
                      update({ sortBy, sortOrder: defaultOrder(sortBy) });
                    }}
                  >
                    {SORTS.filter(({ value }) => value !== "relevance" || params.query).map(({ value, label }) => (
                      <DropdownMenuRadioItem key={value} value={value} className="text-xs">
                        {label}
                      </DropdownMenuRadioItem>
                    ))}
                  </DropdownMenuRadioGroup>
                </DropdownMenuContent>
              </DropdownMenu>
              <ButtonGroup>
                {(
                  [
                    { mode: "grid", label: "Card view", Icon: LayoutGrid },
                    { mode: "table", label: "Table view", Icon: Table2 },
                  ] as const
                ).map(({ mode, label, Icon }) => (
                  <Button
                    key={mode}
                    variant="outline"
                    size="icon"
                    onClick={() => setView(mode)}
                    aria-label={label}
                    aria-pressed={view === mode}
                    className={cn(
                      "h-9 w-9 border-border bg-muted/40",
                      view === mode
                        ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    <Icon size={14} />
                  </Button>
                ))}
              </ButtonGroup>
            </>
          }
        />

        <div className="mt-4 space-y-3">
          <SearchBarShell isActive={isFetching} icon={<Search size={18} strokeWidth={1.5} />}>
            <SearchInput
              ariaLabel="Search organizations"
              placeholder="Search by name..."
              value={params.query ?? ""}
              // a name search ranks the exact name first (then prefix, contains); clearing it goes back to most mentioned
              onSearch={(query) =>
                update({
                  query: query || undefined,
                  ...(query && params.sortBy === "mentionCount" ? { sortBy: "relevance", sortOrder: "desc" } : {}),
                  ...(!query && params.sortBy === "relevance" ? { sortBy: "mentionCount", sortOrder: "desc" } : {}),
                })
              }
            />
            <label
              className="flex shrink-0 items-center gap-2 pr-1 text-xs text-muted-foreground"
              title="Hide sub-organizations of another organization in these datasets; open an organization to see its chart"
            >
              <ListTree size={14} className="text-primary" />
              Top level only
              <Switch checked={!!params.isTopLevel} onCheckedChange={(on) => update({ isTopLevel: on || undefined })} />
            </label>
          </SearchBarShell>

          <OrganizationFilters
            value={filters}
            onChange={(next) => update(next)}
            onClear={clearAll}
            showClear={isFiltered}
          />
        </div>

        <main ref={fitRef} className="mt-6 mb-6 min-h-0 flex-1 overflow-y-auto">
          {isError ? (
            <PageError
              title="Couldn’t load organizations"
              body="The request failed. This is usually temporary — try again."
              onRetry={() => refetch()}
            />
          ) : isPending || !fit.pageSize ? (
            <PageLoading icon={Building2} label="Loading organizations…" onRetry={() => refetch()} />
          ) : organizations.length === 0 ? (
            <EmptyState
              icon={Building2}
              title="No organizations found"
              body={
                isFiltered
                  ? "No organizations match the current search and filters."
                  : "Extract entities or create one manually."
              }
              action={
                isFiltered ? (
                  <Button variant="outline" size="sm" className="h-8 text-xs" onClick={clearAll}>
                    Clear filters
                  </Button>
                ) : undefined
              }
            />
          ) : view === "table" ? (
            <OrganizationsTable
              organizations={organizations}
              sortBy={params.sortBy ?? "mentionCount"}
              sortOrder={params.sortOrder ?? "desc"}
              onSortChange={changeSort}
              selection={selection}
            />
          ) : (
            <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${fit.columns}, minmax(0, 1fr))` }}>
              {organizations.map((org) => {
                const isSelected = selection.selectedIds.has(org.id);
                return (
                  <Link
                    key={org.id}
                    href={`/organizations/${org.id}`}
                    onClick={(event) => {
                      if (!(selection.selectedIds.size > 0 || event.shiftKey)) return;
                      event.preventDefault();
                      selection.toggle(org.id, organizationIds, event.shiftKey);
                    }}
                    aria-pressed={selection.selectedIds.size > 0 ? isSelected : undefined}
                    className={cn(
                      "group relative rounded-lg border border-border bg-card py-3 pl-4 pr-9 transition-colors hover:border-primary/50",
                      isSelected && "border-primary ring-2 ring-primary/40"
                    )}
                  >
                    <button
                      type="button"
                      aria-label={isSelected ? `Deselect ${org.displayName}` : `Select ${org.displayName}`}
                      onClick={(event) => {
                        event.preventDefault();
                        event.stopPropagation();
                        selection.toggle(org.id, organizationIds, event.shiftKey);
                      }}
                      className={cn(
                        "absolute right-3 top-3.5 flex size-4 items-center justify-center rounded border transition-opacity",
                        isSelected
                          ? "border-primary bg-primary text-primary-foreground opacity-100"
                          : "border-border bg-background text-transparent opacity-0 hover:text-muted-foreground group-hover:opacity-100",
                        selection.selectedIds.size > 0 && "opacity-100"
                      )}
                    >
                      <Check size={11} strokeWidth={3} />
                    </button>
                    <span className="flex items-center gap-3">
                      <span className="flex h-9 w-12 shrink-0 items-center justify-center">
                        <EmblemAvatar
                          emblemId={avatars?.[org.id]}
                          fallback={<Building2 size={16} className="text-muted-foreground" />}
                          className="h-9 w-12"
                        />
                      </span>
                      <span className="min-w-0">
                        <span className="flex items-center gap-1.5 text-sm font-medium text-foreground group-hover:text-primary">
                          <span className="truncate">{entityLabel(org.displayName)}</span>
                          {org.isVerified && <BadgeCheck size={13} className="shrink-0 text-primary" />}
                        </span>
                        <span className="mt-1 block truncate text-xs tabular-nums text-muted-foreground">
                          {org.mentionCount.toLocaleString()} mention{org.mentionCount === 1 ? "" : "s"} ·{" "}
                          {org.relationshipCount.toLocaleString()} relationship{org.relationshipCount === 1 ? "" : "s"}
                          {org.subUnitCount > 0 && (
                            <>
                              {" · "}
                              <span className="text-foreground">
                                {org.subUnitCount.toLocaleString()}{" "}
                                {org.subUnitCount === 1 ? "sub-organization" : "sub-organizations"}
                              </span>
                            </>
                          )}
                        </span>
                      </span>
                    </span>
                  </Link>
                );
              })}
            </div>
          )}
        </main>
      </div>

      <PagedFooter
        currentPage={page}
        totalItems={total}
        itemsPerPage={fit.pageSize}
        onPageChange={(next) => {
          setPage(next);
          selection.clear();
        }}
        isLoading={isFetching}
      />

      <FloatAboveFooter>
        <SelectionBar selection={selection} loadedIds={organizationIds}>
          <Button size="sm" className="h-7 gap-1 text-[11px]" onClick={() => setSubUnitsOpen(true)}>
            <ListTree size={12} />
            Make sub-organizations of…
          </Button>
        </SelectionBar>
      </FloatAboveFooter>

      <MakeSubUnitsDialog
        units={selectedOrganizations}
        datasetIds={datasetIds}
        isOpen={isSubUnitsOpen}
        onOpenChange={setSubUnitsOpen}
        onDone={selection.clear}
      />
    </div>
  );
}
