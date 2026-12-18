"use client";

import { FilterBar, FilterChoice, type FilterOption, FilterPill } from "@/components/filter-group";
import { FloatAboveFooter, FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Button } from "@/components/ui/button";
import { AmbiguousHint } from "./ambiguous-hint";
import { AutoCreatedBadge } from "./auto-created-badge";
import {
  HIDEABLE_SOURCE_TAGS,
  type MentionSource,
  MentionSourceFilter,
  sourceExtractors,
} from "./mention-source-filter";
import { MentionThreshold } from "./mention-threshold";
import { CorrespondentBadge } from "./correspondent-badge";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { FeatureChip } from "@/features/entities/components/resolution-feature-chip";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import {
  useMarkEntityAmbiguous,
  useMergeEntities,
  usePickEntityType,
  usePromoteEntities,
  usePromoteEntity,
  useResolveMatch,
  useRetypeEntities,
} from "@/features/entities/hooks/use-entity-matches";
import type { EntityListItem, EntityType, MergeSuggestion } from "@/features/entities/types";
import { cn } from "@/lib/utils";
import {
  ArrowDownAZ,
  ArrowDownWideNarrow,
  BadgeCheck,
  ChevronDown,
  Clock,
  GitMerge,
  Hash,
  Loader2,
  Files,
  Pencil,
  Search,
  Shuffle,
  X,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { entityLabel } from "@/features/entities/lib/entity-label";

const TYPES: FilterOption<EntityType | "all">[] = [
  { value: "all", label: "All" },
  ...(["person", "organization", "location"] as const).map((type) => ({
    value: type,
    label: { person: "People", organization: "Organizations", location: "Locations" }[type],
    Icon: ENTITY_TYPE_META[type].Icon,
    iconClass: ENTITY_TYPE_META[type].textClass,
  })),
];

const VERIFY_MIN_MENTIONS = 10;

/** The Verify list's filters; the page keeps them so the tab's count follows them. */
export interface VerifyFilters {
  sortBy: VerifySort;
  source: MentionSource;
  entityType?: EntityType;
  minMentions: number;
  excludeSourceTags?: string[];
}

type VerifySort = "relevance" | "fileCount" | "mentionCount" | "displayName" | "dateCreated";

const BEST_MATCH: FilterOption<VerifySort> = {
  value: "relevance",
  label: "Best match",
  Icon: Search,
  title: "Exact name first, then names starting with it, containing it, then close spellings",
};

const SORT_OPTIONS: FilterOption<VerifySort>[] = [
  { value: "fileCount", label: "Most files", Icon: Files, title: "Found in the most files, then the most mentions" },
  { value: "mentionCount", label: "Most mentions", Icon: Hash },
  { value: "displayName", label: "Name", Icon: ArrowDownAZ },
  { value: "dateCreated", label: "Newest", Icon: Clock },
];

export const VERIFY_DEFAULTS: VerifyFilters = {
  sortBy: "fileCount",
  source: "any",
  minMentions: VERIFY_MIN_MENTIONS,
  excludeSourceTags: HIDEABLE_SOURCE_TAGS,
};

/** The entity-list parameters for these filters (the same with or without a search). */
export function verifyListParams(filters: VerifyFilters) {
  return {
    provisional: true,
    entityType: filters.entityType,
    excludeSourceTags: filters.excludeSourceTags,
    minMentions: filters.minMentions > 1 ? filters.minMentions : undefined,
    extractors: sourceExtractors(filters.source),
  };
}

/**
 * The Verify step -- auto-created (provisional) entities, strongest evidence first. The resolver
 * creates one when a typed name group matches nothing; verify it before resolving more
 * names to it: keep it (Verify), fix its name, or merge it into the entity it duplicates.
 * Tick rows (across pages) to Verify them all or merge them into one.
 */
export function EntityVerifyList({
  datasetIds,
  filters,
  onFiltersChange,
}: {
  datasetIds: string[];
  filters: VerifyFilters;
  onFiltersChange: (filters: VerifyFilters) => void;
}) {
  const [query, setQuery] = useState("");
  // 53px rows under the 31px "select all" row
  const [fitRef, fit] = useFitPage({ itemHeight: 53, reserved: 31 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { entityType, minMentions, excludeSourceTags } = filters;
  const setEntityType = (value: EntityType | undefined) => onFiltersChange({ ...filters, entityType: value });
  const setMinMentions = (value: number) => onFiltersChange({ ...filters, minMentions: value });
  const setExcludeSourceTags = (value: string[] | undefined) =>
    onFiltersChange({ ...filters, excludeSourceTags: value });
  const { data, isPending, isFetching } = useEntityList(
    {
      datasetIds,
      ...verifyListParams(filters),
      query: query || undefined,
      // best match needs a search; without one it falls back to the default order
      sortBy: filters.sortBy === "relevance" && !query ? "fileCount" : filters.sortBy,
      sortOrder: filters.sortBy === "displayName" ? "asc" : "desc",
      limit: fit.pageSize ?? 0,
      page,
    },
    fit.pageSize !== undefined
  );
  const entities = data?.data ?? [];
  const [selected, setSelected] = useState<Record<string, EntityListItem>>({});
  const selectedList = Object.values(selected);
  const allOnPage = entities.length > 0 && entities.every((e) => selected[e.id]);
  const someOnPage = entities.some((e) => selected[e.id]);
  const clearSelection = () => setSelected({});
  const toggle = (entity: EntityListItem, checked: boolean) =>
    setSelected((prev) => {
      const next = { ...prev };
      if (checked) next[entity.id] = entity;
      else delete next[entity.id];
      return next;
    });
  const togglePage = (checked: boolean) =>
    setSelected((prev) => {
      const next = { ...prev };
      for (const e of entities) {
        if (checked) next[e.id] = e;
        else delete next[e.id];
      }
      return next;
    });
  const sortOptions = query ? [BEST_MATCH, ...SORT_OPTIONS] : SORT_OPTIONS;
  const sortBy = filters.sortBy === "relevance" && !query ? "fileCount" : filters.sortBy;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        <b>Auto-created entities</b> were made by the resolver for names that matched nothing. They already work in
        search, the graph and chat; verifying one marks it as checked. <b>Verify</b> keeps it as a real entity,{" "}
        <b>Edit</b> fixes its name, a <b>merge</b> folds a duplicate (e.g. “Dell Inc” into “Dell”) into the entity it
        repeats, and <b>Ambiguous</b> <AmbiguousHint /> takes apart a name that could be several entities. Tick rows to{" "}
        <b>Verify</b> or <b>Merge</b> several at once — search “Dell” with mentions at least 1 to gather all its
        variants.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <SearchBarShell
          isActive={isFetching}
          icon={<Search size={16} strokeWidth={1.5} />}
          className="w-auto min-w-64 flex-1"
        >
          <SearchInput
            value={query}
            onSearch={(value) => {
              setQuery(value);
              setPage(1);
              // a new search ranks by best match; clearing it returns to the default order
              if (value && !query) onFiltersChange({ ...filters, sortBy: "relevance" });
              if (!value && filters.sortBy === "relevance") onFiltersChange({ ...filters, sortBy: "fileCount" });
            }}
            ariaLabel="Search auto-created entities"
            placeholder="Search auto-created entities…"
          />
        </SearchBarShell>
      </div>
      <FilterBar className="px-1">
        <FilterPill
          label="Sort"
          icon={ArrowDownWideNarrow}
          summary={sortOptions.find((option) => option.value === sortBy)?.label}
          active={false}
          menu
        >
          <FilterChoice
            value={sortBy}
            options={sortOptions}
            onChange={(next) => {
              onFiltersChange({ ...filters, sortBy: next });
              setPage(1);
            }}
          />
        </FilterPill>
        <FilterPill
          label="Type"
          icon={entityType ? ENTITY_TYPE_META[entityType].Icon : undefined}
          summary={entityType ? TYPES.find((option) => option.value === entityType)?.label : undefined}
          onClear={() => {
            setEntityType(undefined);
            setPage(1);
          }}
          menu
        >
          <FilterChoice
            value={entityType ?? "all"}
            options={TYPES}
            onChange={(value) => {
              setEntityType(value === "all" ? undefined : value);
              setPage(1);
            }}
          />
        </FilterPill>
        <MentionSourceFilter
          datasetIds={datasetIds}
          value={filters.source}
          onChange={(source) => {
            onFiltersChange({ ...filters, source });
            setPage(1);
          }}
          excludeSourceTags={excludeSourceTags}
          onExcludeSourceTagsChange={(value) => {
            setExcludeSourceTags(value);
            setPage(1);
          }}
        />
        <MentionThreshold
          value={minMentions}
          onChange={(value) => {
            setMinMentions(value);
            setPage(1);
          }}
        />
      </FilterBar>

      {selectedList.length > 0 && (
        <FloatAboveFooter>
          <SelectionBar selected={selectedList} datasetIds={datasetIds} onDone={clearSelection} />
        </FloatAboveFooter>
      )}

      <div ref={fitRef} className="mb-6 min-h-0 flex-1 overflow-y-auto">
        {isPending || !fit.pageSize ? (
          <div className="flex items-center gap-2 py-10 text-xs text-muted-foreground">
            <Loader2 size={14} className="animate-spin" /> Loading entities…
          </div>
        ) : entities.length === 0 ? (
          <p className="py-10 text-center text-xs italic text-muted-foreground">
            {query || entityType ? "No auto-created entities match." : "Nothing to verify — no auto-created entities."}
          </p>
        ) : (
          <ul className="divide-y divide-border/60 rounded-xl border border-border">
            <li className="flex items-center gap-3 bg-muted/40 px-3 py-1.5 text-[11px] text-muted-foreground">
              <Checkbox
                checked={allOnPage ? true : someOnPage ? "indeterminate" : false}
                onCheckedChange={(checked) => togglePage(checked === true)}
                aria-label="Select all on this page"
              />
              Select all on this page
            </li>
            {entities.map((entity) => (
              <VerifyRow
                key={entity.id}
                entity={entity}
                checked={!!selected[entity.id]}
                onCheckedChange={(checked) => toggle(entity, checked)}
              />
            ))}
          </ul>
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
    </div>
  );
}

function SelectionBar({
  selected,
  datasetIds,
  onDone,
}: {
  selected: EntityListItem[];
  datasetIds: string[];
  onDone: () => void;
}) {
  const verify = usePromoteEntities(onDone);
  const merge = useMergeEntities(onDone);
  const [mergeOpen, setMergeOpen] = useState(false);
  const types = new Set(selected.map((e) => e.entityType));
  const mergeType = types.size === 1 ? selected[0].entityType : undefined;
  const busy = verify.isPending || merge.isPending;
  const mergeInto = (targetId: string, targetName: string) => {
    setMergeOpen(false);
    merge.mutate(
      {
        targetId,
        sourceIds: selected.map((e) => e.id).filter((id) => id !== targetId),
      },
      { onSuccess: () => toast.success(`Merged into ${targetName}`) }
    );
  };

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-popover px-3 py-1.5 text-[11px] shadow-lg">
      <b className="text-foreground">{selected.length.toLocaleString()} selected</b>
      <Button size="sm" variant="ghost" className="h-6 gap-1 px-2 text-[11px]" onClick={onDone} disabled={busy}>
        <X size={11} /> Clear
      </Button>
      <div className="ml-auto flex items-center gap-1.5">
        <Popover open={mergeOpen} onOpenChange={setMergeOpen}>
          <PopoverTrigger asChild>
            <Button
              size="sm"
              variant="outline"
              disabled={busy || !mergeType}
              className="h-7 gap-1 text-[11px]"
              title={mergeType ? "Fold the selected entities into one" : "Select entities of one type to merge"}
            >
              <GitMerge size={12} /> Merge {selected.length}…
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-80 space-y-2 border-border bg-popover p-3 text-xs" align="end">
            <p className="text-[11px] text-muted-foreground">
              Keep which one? The others fold into it — their mentions move over and their names become aliases.
            </p>
            <ul className="max-h-48 space-y-1 overflow-y-auto">
              {[...selected]
                .sort((a, b) => b.mentionCount - a.mentionCount)
                .map((e) => (
                  <li key={e.id}>
                    <button
                      type="button"
                      className="flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-muted"
                      onClick={() => mergeInto(e.id, entityLabel(e.displayName))}
                    >
                      <span className="flex-1 truncate font-medium">{entityLabel(e.displayName)}</span>
                      <span className="shrink-0 text-[11px] text-muted-foreground">
                        {e.mentionCount.toLocaleString()} mentions
                      </span>
                    </button>
                  </li>
                ))}
            </ul>
            {mergeType && (
              <div className="space-y-1 border-t border-border/60 pt-2">
                <p className="text-[11px] text-muted-foreground">Or merge all into an existing entity</p>
                <EntityPicker
                  datasetIds={datasetIds}
                  entityTypes={[mergeType]}
                  onSelect={(id, name) => mergeInto(id, name ?? "entity")}
                  placeholder="Find an entity…"
                  excludeIds={selected.map((e) => e.id)}
                  className="rounded-md border border-border [&_[cmdk-list]]:max-h-48"
                  inline
                />
              </div>
            )}
          </PopoverContent>
        </Popover>
        <ChangeTypeMenu entities={selected} onDone={onDone}>
          <Button size="sm" variant="outline" disabled={busy} className="h-7 gap-1 text-[11px]">
            Change type <ChevronDown size={12} />
          </Button>
        </ChangeTypeMenu>
        <Button
          size="sm"
          disabled={busy}
          onClick={() =>
            verify.mutate(
              selected.map((e) => e.id),
              {
                onSuccess: ({ promoted }) => toast.success(`Verified ${promoted.toLocaleString()}`),
              }
            )
          }
          className="h-7 gap-1 text-[11px]"
          title="Keep each as a real entity; dismisses their possible-duplicate suggestions"
        >
          <BadgeCheck size={12} /> Verify {selected.length}
        </Button>
      </div>
    </div>
  );
}

const RETYPE_TARGETS: EntityType[] = ["person", "organization", "location"];

/** Retype auto-created entities -- e.g. `Maplecrest Towers` minted as a person, `DELAWARE` as an organization. */
function ChangeTypeMenu({
  entities,
  onDone,
  children,
}: {
  entities: EntityListItem[];
  onDone?: () => void;
  children: React.ReactNode;
}) {
  const retype = useRetypeEntities(onDone);
  const current = new Set(entities.map((e) => e.entityType));

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={retype.isPending}>
        {children}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="text-xs">
        <DropdownMenuLabel className="text-[11px] text-muted-foreground">Change type to</DropdownMenuLabel>
        {RETYPE_TARGETS.filter((type) => !(current.size === 1 && current.has(type))).map((type) => {
          const { Icon, label, textClass } = ENTITY_TYPE_META[type];
          return (
            <DropdownMenuItem
              key={type}
              className="gap-2 text-xs"
              onSelect={() =>
                retype.mutate(
                  { entityIds: entities.map((e) => e.id), entityType: type },
                  {
                    onSuccess: ({ retyped, placesMatched }) =>
                      toast.success(
                        retyped === 1
                          ? `${entities[0].displayName} is now ${label.toLowerCase()}`
                          : `Changed ${retyped} to ${label.toLowerCase()}`,
                        placesMatched
                          ? {
                              description: `${placesMatched} matched a known place and merged into it`,
                            }
                          : undefined
                      ),
                  }
                )
              }
            >
              <Icon size={12} className={textClass} /> {label}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function VerifyRow({
  entity,
  checked,
  onCheckedChange,
}: {
  entity: EntityListItem;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const verify = usePromoteEntity();
  const ambiguous = useMarkEntityAmbiguous(() => toast.success(`"${entity.displayName}" marked ambiguous`));
  const meta = ENTITY_TYPE_META[entity.entityType];

  return (
    <li className={cn("flex flex-wrap items-center gap-x-3 gap-y-1.5 p-3", checked && "bg-primary/5")}>
      <Checkbox
        checked={checked}
        onCheckedChange={(value) => onCheckedChange(value === true)}
        aria-label={`Select ${entity.displayName}`}
      />
      <div className="flex min-w-0 flex-1 items-center gap-2 text-xs">
        {meta?.Icon && <meta.Icon size={13} className={cn("shrink-0", meta.textClass)} aria-hidden />}
        <Link href={`/entities/${entity.id}`} className="truncate font-medium text-foreground hover:underline">
          {entityLabel(entity.displayName)}
        </Link>
        <ChangeTypeMenu entities={[entity]}>
          <button
            type="button"
            className="inline-flex shrink-0 items-center gap-0.5 rounded px-1 text-[11px] uppercase tracking-wide text-muted-foreground/70 hover:bg-muted hover:text-foreground"
            title="Change type"
          >
            {meta?.label} <ChevronDown size={10} />
          </button>
        </ChangeTypeMenu>
        <AutoCreatedBadge />
        <span className="shrink-0 text-[11px] text-muted-foreground">
          {entity.mentionCount.toLocaleString()} mention
          {entity.mentionCount === 1 ? "" : "s"} · {entity.fileCount.toLocaleString()} file
          {entity.fileCount === 1 ? "" : "s"}
        </span>
        {entity.isCorrespondent && <CorrespondentBadge />}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button asChild size="sm" variant="outline" className="h-7 gap-1 text-[11px]">
          <Link href={`/entities/${entity.id}`}>
            <Pencil size={12} /> Edit
          </Link>
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={ambiguous.isPending}
          onClick={() => ambiguous.mutate(entity.id)}
          className="h-7 gap-1 text-[11px]"
          title="Could be several entities: take it apart and leave its mentions unresolved, suggestions kept"
        >
          <Shuffle size={12} /> Ambiguous
        </Button>
        <Button
          size="sm"
          disabled={verify.isPending}
          onClick={() => verify.mutate(entity.id)}
          className="h-7 gap-1 text-[11px]"
          title="Keep it as a real entity; dismisses its possible-duplicate suggestions"
        >
          <BadgeCheck size={12} /> Verify
        </Button>
      </div>
      {(entity.mergeSuggestions ?? []).length > 0 && (
        <ul className="basis-full space-y-1 pl-7">
          {entity.mergeSuggestions!.map((suggestion) =>
            suggestion.entityType === entity.entityType ? (
              <MergeSuggestionRow key={suggestion.matchId} suggestion={suggestion} />
            ) : (
              <TypeDisagreementRow key={suggestion.matchId} entity={entity} suggestion={suggestion} />
            )
          )}
        </ul>
      )}
    </li>
  );
}

const withArticle = (word: string) => `${/^[aeiou]/i.test(word) ? "an" : "a"} ${word}`;

/**
 * Same name minted as two types (`T F Wexley` the person and the organization): pick the
 * type and the two become one entity of it; "Both" keeps them apart. A verified other
 * entity keeps its type -- change it on its own page.
 */
function TypeDisagreementRow({ entity, suggestion }: { entity: EntityListItem; suggestion: MergeSuggestion }) {
  const pick = usePickEntityType();
  const decide = useResolveMatch();
  const busy = pick.isPending || decide.isPending;
  const other = { id: suggestion.entityId, entityType: suggestion.entityType };
  const label = (type: EntityType) => ENTITY_TYPE_META[type]?.label.toLowerCase() ?? type;

  const choose = (entityType: EntityType) => {
    const keepOther = !suggestion.entityIsProvisional || other.entityType === entityType;
    pick.mutate(
      {
        targetId: keepOther ? other.id : entity.id,
        source: keepOther ? entity : other,
        entityType,
      },
      {
        onSuccess: () => toast.success(`${entity.displayName} is one ${label(entityType)}`),
        onError: () => toast.error("Couldn't change the type"),
      }
    );
  };

  return (
    <li className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
      <GitMerge size={11} className="shrink-0 text-annotation" />
      <span>
        Also auto-created as{" "}
        <Link href={`/entities/${suggestion.entityId}`} className="font-medium text-foreground hover:underline">
          {withArticle(label(suggestion.entityType))}
        </Link>
        {!suggestion.entityIsProvisional && " (verified)"} — which is it?
      </span>
      <span className="ml-auto flex items-center gap-1">
        {[entity.entityType, suggestion.entityType].map((type) => {
          const meta = ENTITY_TYPE_META[type];
          const locked = !suggestion.entityIsProvisional && type !== suggestion.entityType;
          return (
            <Button
              key={type}
              size="sm"
              variant="outline"
              disabled={busy || locked}
              className="h-6 gap-1 px-2 text-[11px]"
              onClick={() => choose(type)}
              title={
                locked
                  ? `The ${label(suggestion.entityType)} is verified -- change its type on its page`
                  : `One ${label(type)}: the two merge, mentions and links move over`
              }
            >
              {meta?.Icon && <meta.Icon size={11} className={meta.textClass} />}
              {meta?.label ?? type}
            </Button>
          );
        })}
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          className="h-6 px-2 text-[11px] text-muted-foreground"
          onClick={() => decide.mutate({ matchId: suggestion.matchId, status: "rejected" })}
          title="Two different things that share a name"
        >
          Both
        </Button>
      </span>
    </li>
  );
}

/** "May be the same as X": merge folds this auto-created entity into X; keep apart says it isn't. */
function MergeSuggestionRow({ suggestion }: { suggestion: MergeSuggestion }) {
  const decide = useResolveMatch();
  const meta = ENTITY_TYPE_META[suggestion.entityType];
  return (
    <li className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
      <GitMerge size={11} className="shrink-0 text-annotation" />
      May be the same as
      <Link
        href={`/entities/${suggestion.entityId}`}
        className="inline-flex items-center gap-1 font-medium text-foreground hover:underline"
      >
        {meta?.Icon && <meta.Icon size={11} className={meta.textClass} />}
        {suggestion.entityName}
      </Link>
      {suggestion.entityIsProvisional && <span className="text-muted-foreground/70">(auto-created)</span>}
      <span className="tabular-nums">{Math.round(suggestion.similarityScore * 100)}%</span>
      {suggestion.features.map((feature) => (
        <FeatureChip key={feature.name} feature={feature} />
      ))}
      <span className="ml-auto flex items-center gap-1">
        <Button
          size="sm"
          disabled={decide.isPending}
          className="h-6 gap-1 px-2 text-[11px]"
          onClick={() => decide.mutate({ matchId: suggestion.matchId, status: "confirmed" })}
          title="Fold this entity into it: mentions, links and reviews move over; its name becomes an alias"
        >
          <GitMerge size={11} /> Merge
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={decide.isPending}
          className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
          onClick={() => decide.mutate({ matchId: suggestion.matchId, status: "rejected" })}
        >
          <X size={11} /> Keep apart
        </Button>
      </span>
    </li>
  );
}
