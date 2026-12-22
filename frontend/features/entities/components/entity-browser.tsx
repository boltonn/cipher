"use client";

import { EmptyState } from "@/components/empty-state";
import { PageError, PageLoading } from "@/components/page-loading";
import { Pagination } from "@/components/pagination";
import { FooterSlotPortal, PagedFooter, useFooterSlot } from "@/components/page-footer-bar";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EntitiesTable } from "@/features/entities/components/entities-table";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import {
  EMPTY_ENTITY_FILTERS,
  EntitySearchFilters,
  entityRefinementsActive,
  type EntityFilters,
} from "@/features/entities/components/entity-search-filters";
import { useEntityBreakdown, useEntityList } from "@/features/entities/hooks/use-entities";
import { entitiesService } from "@/features/entities/api";
import { DiscoverableMatchesNote } from "@/features/datasets/components/discoverable-matches-note";
import { useDiscoverableQuery } from "@/features/datasets/hooks/use-discoverable-matches";
import { ENTITY_TYPES, type EntityListItem, type EntitySortKey, type EntityType } from "@/features/entities/types";
import { cn } from "@/lib/utils";
import { Search, Shapes } from "lucide-react";
import { useState, type ReactNode } from "react";

const ALL_TYPES = "__all__";

interface EntityBrowserProps {
  datasetIds: string[];
  initialQuery?: string;
  initialFilters?: EntityFilters;
  /** Rows per page when not inside a `PageFooterSlot` (there, as many as fit). */
  pageSize?: number;
  /** shown between the type counts and the table, e.g. what is picked */
  header?: ReactNode;
  selectedIds?: ReadonlySet<string>;
  onSelectionChange?: (ids: Set<string>) => void;
  selectOnRowClick?: boolean;
  onOpenResolve?: (entity: EntityListItem) => void;
  /** "All discoverable datasets" is on in the page's dataset picker: check them for this name search. */
  checkDiscoverable?: boolean;
}

/**
 * Find entities: type, name search, type-specific filters, counts by type, a sortable
 * paged table. The Entities tab and the graph's "Browse entities" share it.
 */
export function EntityBrowser({
  datasetIds,
  initialQuery = "",
  initialFilters = {},
  pageSize = 15,
  header,
  selectedIds,
  onSelectionChange,
  selectOnRowClick,
  onOpenResolve,
  checkDiscoverable = false,
}: EntityBrowserProps) {
  const footerSlot = useFooterSlot();
  // 45px rows under a 40px header
  const [fitRef, fit] = useFitPage({ itemHeight: 45, reserved: 42 });
  const LIMIT = footerSlot ? fit.pageSize : pageSize;
  const [query, setQuery] = useState(initialQuery);
  const [filters, setFilters] = useState<EntityFilters>(initialFilters);
  const [page, setPage] = usePageNumber(LIMIT);
  const [sort, setSort] = useState<{
    by: EntitySortKey;
    order: "asc" | "desc";
  }>({ by: "mentionCount", order: "desc" });

  const searchParams = {
    datasetIds,
    query: query || undefined,
    entityType: filters.entityType,
    selectorType: filters.selectorType,
    selectorSubtype: filters.selectorSubtype,
    country: filters.country,
    hasCountry: filters.hasCountry,
    tags: filters.tags,
    negativeTags: filters.negativeTags,
    dateOfBirthFrom: filters.dobFrom?.slice(0, 10),
    dateOfBirthTo: filters.dobTo?.slice(0, 10),
  };
  const listQuery = useEntityList(
    { ...searchParams, sortBy: sort.by, sortOrder: sort.order, limit: LIMIT ?? 0, page },
    LIMIT !== undefined
  );
  const discoverable = useDiscoverableQuery({
    queryKey: ["entities", searchParams],
    queryFn: () => entitiesService.listDiscoverable({ ...searchParams, limit: 1, page: 1 }),
    enabled: checkDiscoverable && !!query && listQuery.isSuccess,
  });
  const breakdown = useEntityBreakdown(datasetIds);
  const entities = listQuery.data?.data ?? [];
  const total = listQuery.data?.total ?? 0;
  const resetPage = () => setPage(1);

  const changeSort = (by: EntitySortKey) => {
    setSort((prev) =>
      prev.by === by
        ? { by, order: prev.order === "asc" ? "desc" : "asc" }
        : { by, order: by === "displayName" ? "asc" : "desc" }
    );
    setPage(1);
  };
  const clearAll = () => {
    setQuery("");
    setFilters({ ...EMPTY_ENTITY_FILTERS });
    resetPage();
  };
  const changeType = (raw: string) => {
    const entityType = raw === ALL_TYPES ? undefined : (raw as EntityType);
    setFilters({
      ...filters,
      entityType,
      selectorType: undefined,
      selectorSubtype: undefined,
      country: undefined,
      hasCountry: undefined,
      tags: undefined,
      negativeTags: undefined,
      dobFrom: undefined,
      dobTo: undefined,
    });
    resetPage();
  };
  const typeMeta = filters.entityType ? ENTITY_TYPE_META[filters.entityType] : null;
  const filtered = entityRefinementsActive(filters) || !!query;

  return (
    <div className={cn("space-y-4", footerSlot && "flex min-h-0 flex-1 flex-col")}>
      <SearchBarShell
        isActive={listQuery.isFetching}
        icon={<Search size={18} strokeWidth={1.5} />}
        leading={
          <Select value={filters.entityType ?? ALL_TYPES} onValueChange={changeType}>
            <SelectTrigger
              aria-label="Entity type"
              className="h-7 w-auto gap-1.5 border-0 bg-transparent px-1.5 text-xs font-semibold shadow-none hover:bg-muted/50 focus-visible:ring-0 [&_svg]:opacity-100"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_TYPES} className="text-xs">
                <span className="flex items-center gap-2">
                  <Shapes size={12} className="text-muted-foreground" />
                  All types
                </span>
              </SelectItem>
              <SelectSeparator />
              {ENTITY_TYPES.map((t) => {
                const meta = ENTITY_TYPE_META[t];
                return (
                  <SelectItem key={t} value={t} className="text-xs">
                    <span className="flex items-center gap-2">
                      <meta.Icon size={12} className={meta.textClass} />
                      {meta.label}
                    </span>
                  </SelectItem>
                );
              })}
            </SelectContent>
          </Select>
        }
      >
        <SearchInput
          value={query}
          onSearch={(q) => {
            setQuery(q);
            resetPage();
          }}
          ariaLabel="Search entities"
          placeholder={typeMeta ? `Search ${typeMeta.label.toLowerCase()} names…` : "Search by name…"}
        />
      </SearchBarShell>

      <EntitySearchFilters
        value={filters}
        onChange={(next) => {
          setFilters(next);
          resetPage();
        }}
        queryActive={!!query}
        onClear={clearAll}
      />

      <DiscoverableMatchesNote
        discoverableMatches={discoverable.discoverableMatches}
        isChecking={discoverable.isChecking}
        lead="Entities with this name are also in"
      />

      {footerSlot && (
        <TypeSummary
          items={breakdown.data?.byEntityType ?? []}
          active={filters.entityType}
          onPick={(t) => changeType(t === filters.entityType ? ALL_TYPES : t)}
        />
      )}
      {header}

      <div ref={footerSlot ? fitRef : undefined} className={cn(footerSlot && "mb-6 min-h-0 flex-1 overflow-y-auto")}>
        {listQuery.isError ? (
          <PageError
            title="Couldn’t load entities"
            body="The request for this dataset’s entities failed. This is usually temporary."
            onRetry={() => listQuery.refetch()}
          />
        ) : listQuery.isPending || !LIMIT ? (
          <PageLoading className="py-24" label="Loading entities…" onRetry={() => listQuery.refetch()} />
        ) : entities.length === 0 ? (
          <EmptyState
            icon={Shapes}
            title={filtered ? "No matches" : "No entities yet"}
            body={
              filtered
                ? "Nothing in this dataset matches the current search and filters."
                : "This dataset has no entities. Run entity extraction to pull names, selectors, and relationships out of its files."
            }
            action={
              filtered ? (
                <Button variant="outline" size="sm" className="h-8 text-xs" onClick={clearAll}>
                  Clear filters
                </Button>
              ) : undefined
            }
          />
        ) : (
          <>
            {!footerSlot && (
              <TypeSummary
                items={breakdown.data?.byEntityType ?? []}
                active={filters.entityType}
                onPick={(t) => changeType(t === filters.entityType ? ALL_TYPES : t)}
              />
            )}
            <EntitiesTable
              entities={entities}
              selectedIds={selectedIds}
              onSelectionChange={onSelectionChange}
              selectOnRowClick={selectOnRowClick}
              sortBy={sort.by}
              sortOrder={sort.order}
              onSortChange={changeSort}
              onOpenResolve={onOpenResolve}
            />
            {!footerSlot && (
              <Pagination
                currentPage={page}
                totalItems={total}
                itemsPerPage={pageSize}
                onPageChange={setPage}
                isLoading={listQuery.isFetching}
              />
            )}
          </>
        )}
      </div>
      {footerSlot && (
        <FooterSlotPortal>
          <PagedFooter
            currentPage={page}
            totalItems={total}
            itemsPerPage={LIMIT}
            onPageChange={setPage}
            isLoading={listQuery.isFetching}
          />
        </FooterSlotPortal>
      )}
    </div>
  );
}

function TypeSummary({
  items,
  active,
  onPick,
}: {
  items: { key: string; count: number }[];
  active?: EntityType;
  onPick: (type: EntityType) => void;
}) {
  const known = items.filter((i): i is { key: EntityType; count: number } =>
    (ENTITY_TYPES as readonly string[]).includes(i.key)
  );
  if (known.length === 0) return null;
  return (
    <div className="mb-3 flex flex-wrap gap-2">
      {known.map(({ key, count }) => {
        const meta = ENTITY_TYPE_META[key];
        return (
          <button
            key={key}
            type="button"
            aria-pressed={active === key}
            onClick={() => onPick(key)}
            className={cn(
              "flex items-center gap-2 rounded-lg border px-3 py-1.5 text-left transition-colors",
              active === key ? "border-primary/50 bg-primary/5" : "border-border hover:bg-muted/40"
            )}
          >
            <meta.Icon size={13} className={meta.textClass} />
            <span className="text-sm font-semibold tabular-nums text-foreground">{count.toLocaleString()}</span>
            <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{meta.label}</span>
          </button>
        );
      })}
    </div>
  );
}
