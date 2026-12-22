"use client";

import { Pagination } from "@/components/pagination";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { CorrespondentBadge } from "./correspondent-badge";
import { FilterBar, FilterChoice, type FilterOption, FilterPill, FilterToggle } from "@/components/filter-group";
import { AmbiguousHint } from "./ambiguous-hint";
import { EditNameGroupName } from "./edit-name-group-name";
import { EntityPicker, type PinnedEntity } from "./entity-picker";
import {
  HIDEABLE_SOURCE_TAGS,
  type MentionSourceGroup,
  MentionSourceFilter,
  groupSources,
} from "./mention-source-filter";
import { MentionThreshold } from "./mention-threshold";
import { Switch } from "@/components/ui/switch";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { AutoCreatedBadge } from "@/features/entities/components/auto-created-badge";
import { FeatureChip } from "@/features/entities/components/resolution-feature-chip";
import { useResolveMatch, useResolveMatchesBatch } from "@/features/entities/hooks/use-entity-matches";
import {
  useDismissNameGroup,
  useSetNameGroupAmbiguous,
  useDismissNameGroups,
  useResolveNameGroup,
  useNameGroupFiles,
  useNameGroupNamedPeople,
  useResolveNameGroups,
  useUnresolvedNameGroups,
} from "@/features/entities/hooks/use-mentions";
import type { EntityMatch, EntityType, NameGroupFile, UnresolvedNameGroup } from "@/features/entities/types";
import { mentionSearchHref } from "@/features/search/links";
import { cn } from "@/lib/utils";
import {
  ArrowDownAZ,
  ArrowDownWideNarrow,
  Building2,
  Check,
  ChevronDown,
  Files,
  Link2,
  Hash,
  HelpCircle,
  Loader2,
  MapPin,
  RotateCcw,
  Search,
  Shuffle,
  Sparkles,
  TextCursorInput,
  TextSearch,
  TriangleAlert,
  User,
  X,
  Eye,
} from "lucide-react";
import { DatasetName } from "@/features/datasets/components/dataset-name";
import { useFile } from "@/features/files/api";
import { FileViewerDialog } from "@/features/files/components/file-viewer-dialog";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

const PAGE_SIZE = 25;
const CLEAN_MIN = 0.95;
const SNIPPET_RADIUS = 90;
const GUIDE_HREF = "/entities/resolution-guide";

/** Which names: the open queue, or the ones set aside as ambiguous. */
type QueueList = "open" | "ambiguous";

const RESOLVE_MIN_MENTIONS = 3;

/** The Resolve queue's filters; the page keeps them so the tab's count follows them. */
export interface ResolveFilters {
  sortBy: ResolveSort;
  source: MentionSourceGroup;
  list: QueueList;
  /** only names the resolver suggests an entity for */
  suggestedOnly: boolean;
  minMentions: number;
  excludeSourceTags?: string[];
}

type ResolveSort = "fileCount" | "mentionCount" | "displayName";

const SORT_OPTIONS: FilterOption<ResolveSort>[] = [
  { value: "fileCount", label: "Most files", Icon: Files, title: "Found in the most files, then the most mentions" },
  { value: "mentionCount", label: "Most mentions", Icon: Hash },
  { value: "displayName", label: "Name", Icon: ArrowDownAZ },
];

export const RESOLVE_DEFAULTS: ResolveFilters = {
  sortBy: "fileCount",
  source: "any",
  list: "open",
  suggestedOnly: false,
  minMentions: RESOLVE_MIN_MENTIONS,
  excludeSourceTags: HIDEABLE_SOURCE_TAGS,
};

/** The queue parameters for these filters (a focus on one entity lists all its names, so no mention floor). */
export function resolveQueueParams(filters: ResolveFilters, { focused }: { focused?: boolean } = {}) {
  return {
    sortBy: filters.sortBy,
    excludeSourceTags: filters.excludeSourceTags,
    hasResolution: filters.suggestedOnly || undefined,
    ambiguous: filters.list === "ambiguous" || undefined,
    minMentions: !focused && filters.minMentions > 1 ? filters.minMentions : undefined,
    sources: groupSources(filters.source),
  };
}

/** What a name can be linked to: the types a name stands for (not selectors, vehicles or events). */
const LINKABLE_TYPES: EntityType[] = ["person", "organization", "location", "group"];

const CREATE_TYPES: { type: EntityType; label: string; Icon: typeof User }[] = [
  { type: "person", label: "Person", Icon: User },
  { type: "organization", label: "Organization", Icon: Building2 },
  { type: "location", label: "Location", Icon: MapPin },
];

/** A suggestion safe to accept in bulk: high score, no conflicting feature, a verified entity. */
function isClean(group: UnresolvedNameGroup): boolean {
  const top = group.resolutions[0];
  return (
    !!top &&
    top.similarityScore >= CLEAN_MIN &&
    !top.entityIsProvisional &&
    !(top.explanation?.features ?? []).some((f) => f.level === "conflict")
  );
}

const groupKey = (group: UnresolvedNameGroup) => `${group.datasetId}:${group.normalizedValue}`;

const escapeRegExp = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The snippet cut around the first place the name is written in it (as a whole word), so the highlight is always visible. */
function snippetAround(context: string, names: (string | null | undefined)[]) {
  for (const name of names) {
    if (!name?.trim()) continue;
    const match = new RegExp(`(?<![\\p{L}\\p{N}])${escapeRegExp(name.trim())}(?![\\p{L}\\p{N}])`, "iu").exec(context);
    if (!match) continue;
    const at = match.index;
    const end = at + match[0].length;
    const from = Math.max(0, at - SNIPPET_RADIUS);
    const to = Math.min(context.length, end + SNIPPET_RADIUS);
    return {
      before: `${from > 0 ? "…" : ""}${context.slice(from, at)}`,
      name: match[0],
      after: `${context.slice(end, to)}${to < context.length ? "…" : ""}`,
    };
  }
  return null;
}

/**
 * The Resolve queue -- one card per name group (every unresolved mention of one name).
 * For each, decide which entity the name refers to: accept or reject a suggested
 * resolution, resolve it to another existing entity, create a new entity, or mark it
 * "not an entity". Every decision applies to all of the group's mentions at once.
 */
export function NameResolutionQueue({
  datasetIds,
  filters,
  onFiltersChange,
  focus,
  onClearFocus,
}: {
  datasetIds: string[];
  filters: ResolveFilters;
  onFiltersChange: (filters: ResolveFilters) => void;
  /** narrow to names with a pending resolution to this entity (its "N to resolve" badge) */
  focus?: { id: string; name: string } | null;
  onClearFocus?: () => void;
}) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const { list, suggestedOnly, minMentions } = filters;
  // a focus on one entity lists every name suggested for it
  const thresholded = !focus;
  const [selected, setSelected] = useState<Map<string, UnresolvedNameGroup>>(new Map());
  const clearSelection = () => setSelected(new Map());
  // ambiguous names open one at a time ("" = none); the first is open until another is picked
  const [openKey, setOpenKey] = useState<string | null>(null);
  /** Change filters: back to page one, nothing selected. */
  const refilter = (changes: Partial<ResolveFilters>) => {
    onFiltersChange({ ...filters, ...changes });
    setPage(1);
    clearSelection();
  };
  const toggle = (group: UnresolvedNameGroup, checked: boolean) =>
    setSelected((current) => {
      const next = new Map(current);
      if (checked) next.set(groupKey(group), group);
      else next.delete(groupKey(group));
      return next;
    });
  const { data, isPending, isFetching } = useUnresolvedNameGroups({
    datasetIds,
    q,
    ...resolveQueueParams(filters, { focused: !!focus }),
    entityId: focus?.id,
    page,
  });
  const groups = data?.data ?? [];
  const total = data?.total ?? 0;
  const ambiguous = list === "ambiguous";
  // the same filters on the other list, so the toggle's count matches what switching shows
  const otherCount =
    useUnresolvedNameGroups({
      datasetIds,
      q,
      ...resolveQueueParams({ ...filters, list: ambiguous ? "open" : "ambiguous" }, { focused: !!focus }),
      entityId: focus?.id,
      page: 1,
    }).data?.total ?? 0;
  const ambiguousCount = ambiguous ? total : otherCount;
  const clean = ambiguous ? [] : groups.filter(isClean);
  const batch = useResolveMatchesBatch();
  const returnToAll = () => {
    toast.success(`Every name suggested for ${focus?.name} is resolved`);
    onClearFocus?.();
  };
  const onLastDecided = focus && total <= 1 ? returnToAll : undefined;

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex min-h-0 flex-1 flex-col gap-3">
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          Each card is a <b>name group</b> — every unresolved mention of one name. Decide which <b>entity</b> it refers
          to: <b>Accept</b> or <b>Reject</b> a suggested entity, <b>link it to an existing entity</b>,{" "}
          <b>create a new entity</b>, set it aside as <b>ambiguous</b>, or mark it <b>not an entity</b>. The decision
          applies to all of the group&apos;s mentions; an ambiguous name is decided file by file instead.{" "}
          <Link href={GUIDE_HREF} className="inline-flex items-center gap-0.5 text-primary hover:underline">
            <HelpCircle size={11} /> How resolution works
          </Link>
        </p>

        {focus && (
          <div className="flex items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-1.5 text-[11px]">
            Names suggested for <b className="text-foreground">{focus.name}</b>
            <Button size="sm" variant="ghost" className="ml-auto h-6 px-2 text-[11px]" onClick={onClearFocus}>
              Show all names
            </Button>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <SearchBarShell
            isActive={isFetching}
            icon={<Search size={16} strokeWidth={1.5} />}
            className="w-auto min-w-64 flex-1"
          >
            <SearchInput
              value={q}
              onSearch={(value) => {
                setQ(value);
                setPage(1);
                clearSelection();
              }}
              ariaLabel="Search names"
              placeholder="Search names…"
            />
          </SearchBarShell>
        </div>
        <FilterBar className="px-1">
          <FilterPill
            label="Sort"
            icon={ArrowDownWideNarrow}
            summary={SORT_OPTIONS.find((option) => option.value === filters.sortBy)?.label}
            active={false}
            menu
          >
            <FilterChoice value={filters.sortBy} options={SORT_OPTIONS} onChange={(sortBy) => refilter({ sortBy })} />
          </FilterPill>
          <MentionSourceFilter
            datasetIds={datasetIds}
            value={filters.source}
            onChange={(source) => refilter({ source })}
            excludeSourceTags={filters.excludeSourceTags}
            onExcludeSourceTagsChange={(excludeSourceTags) => refilter({ excludeSourceTags })}
          />
          {thresholded && (
            <MentionThreshold value={minMentions} onChange={(value) => refilter({ minMentions: value })} />
          )}
          <FilterToggle
            label="Suggested only"
            icon={Sparkles}
            tone="annotation"
            title="Only names with a suggested entity"
            pressed={suggestedOnly}
            onPressedChange={(pressed) => refilter({ suggestedOnly: pressed })}
          />
          <label className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Switch
              size="sm"
              checked={ambiguous}
              onCheckedChange={(checked) => refilter({ list: checked ? "ambiguous" : "open" })}
              aria-label="Show ambiguous names"
            />
            Ambiguous names ({ambiguousCount.toLocaleString()})
            <AmbiguousHint />
          </label>
          {clean.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              disabled={batch.isPending}
              className="ml-auto h-7 gap-1 border-annotation/40 text-[11px] text-annotation hover:text-annotation"
              onClick={() =>
                batch.mutate(
                  {
                    decisions: clean.map((g) => ({
                      matchId: g.resolutions[0].id,
                      status: "confirmed",
                    })),
                  },
                  {
                    onSuccess: focus && clean.length >= total ? returnToAll : undefined,
                  }
                )
              }
              title="Accept the top suggestion on this page where it scores ≥ 0.95, has no conflict, and is a verified entity"
            >
              <Check size={12} /> Accept {clean.length} clear match
              {clean.length === 1 ? "" : "es"}
            </Button>
          )}
        </FilterBar>

        {/* cards vary in height (a suggestion, an open file list), so the page size stays fixed and the list scrolls */}
        <div className="mb-6 min-h-0 flex-1 overflow-y-auto">
          {isPending ? (
            <div className="flex items-center gap-2 py-10 text-xs text-muted-foreground">
              <Loader2 size={14} className="animate-spin" /> Loading names…
            </div>
          ) : groups.length === 0 ? (
            <div className="py-10 text-center text-xs italic text-muted-foreground">
              {focus && !q && list === "open" && !suggestedOnly ? (
                <>
                  Nothing left to resolve for {focus.name}.{" "}
                  <Button size="sm" variant="link" className="h-auto p-0 text-xs" onClick={onClearFocus}>
                    Show all names
                  </Button>
                </>
              ) : ambiguous && !q && !suggestedOnly ? (
                "No names are set aside as ambiguous."
              ) : q || suggestedOnly || focus || minMentions > 1 || filters.source !== "any" ? (
                "No names match."
              ) : (
                "Nothing to resolve — every name is resolved."
              )}
            </div>
          ) : (
            <>
              {!ambiguous && (
                <SelectionBar
                  groups={groups}
                  selected={selected}
                  onSelectAll={(checked) =>
                    setSelected(checked ? new Map(groups.map((g) => [groupKey(g), g])) : new Map())
                  }
                  onDone={clearSelection}
                />
              )}
              <ul className="space-y-2">
                {groups.map((g) => (
                  <NameGroupCard
                    key={groupKey(g)}
                    group={g}
                    isAmbiguous={ambiguous}
                    isOpen={(openKey ?? groupKey(groups[0])) === groupKey(g)}
                    onToggle={(open) => setOpenKey(open ? groupKey(g) : "")}
                    showDataset={datasetIds.length > 1}
                    onDecided={onLastDecided}
                    isSelected={selected.has(groupKey(g))}
                    onSelect={(checked) => toggle(g, checked)}
                  />
                ))}
              </ul>
            </>
          )}
        </div>
        <FooterSlotPortal>
          <PagedFooter
            currentPage={page}
            totalItems={total}
            itemsPerPage={PAGE_SIZE}
            onPageChange={(next) => {
              setPage(next);
              clearSelection();
            }}
            isLoading={isFetching}
          />
        </FooterSlotPortal>
      </div>
    </TooltipProvider>
  );
}

function NameGroupCard({
  group,
  isAmbiguous,
  isOpen,
  onToggle,
  showDataset,
  onDecided,
  isSelected,
  onSelect,
}: {
  group: UnresolvedNameGroup;
  /** listed under Ambiguous: decided per file only, or reopened */
  isAmbiguous: boolean;
  /** an ambiguous card's files are shown (one card at a time) */
  isOpen: boolean;
  onToggle: (open: boolean) => void;
  /** label the card with its dataset (several datasets selected) */
  showDataset: boolean;
  /** called after any decision on this card succeeds */
  onDecided?: () => void;
  isSelected: boolean;
  onSelect: (checked: boolean) => void;
}) {
  const done = { onSuccess: onDecided };
  const datasetId = group.datasetId;
  const decide = useResolveMatch();
  const create = useResolveNameGroup();
  const dismiss = useDismissNameGroup();
  const ambiguity = useSetNameGroupAmbiguous();
  const busy = decide.isPending || create.isPending || dismiss.isPending || ambiguity.isPending;
  const [perFileOpen, setPerFile] = useState(false);
  // an ambiguous name means different entities in different files: only per-file decisions apply
  const perFile = isAmbiguous ? isOpen : perFileOpen;
  const suggestedType = (group.resolutions[0]?.entityType as EntityType | undefined) ?? group.suggestedType;

  return (
    <li className={cn("rounded-lg border bg-card p-3", isSelected ? "border-primary/60" : "border-border")}>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
        {!isAmbiguous && (
          <Checkbox
            checked={isSelected}
            onCheckedChange={(checked) => onSelect(checked === true)}
            aria-label={`Select ${group.surface}`}
          />
        )}
        <span className="text-sm font-semibold text-foreground">{group.surface}</span>
        <span className="text-[11px] text-muted-foreground">
          {group.mentionCount.toLocaleString()} mention
          {group.mentionCount === 1 ? "" : "s"} · {group.fileCount.toLocaleString()} file
          {group.fileCount === 1 ? "" : "s"}
        </span>
        {group.isCorrespondent && <CorrespondentBadge />}
        {showDataset && <DatasetName datasetId={datasetId} />}
        {group.suggestedType && (
          <span className="rounded-full border border-border/60 px-1.5 text-[11px] text-muted-foreground">
            Looks like {group.suggestedType}
          </span>
        )}
        {isAmbiguous && (
          <button
            type="button"
            onClick={() => onToggle(!isOpen)}
            aria-expanded={isOpen}
            className={cn(
              "ml-auto flex items-center gap-1 text-[11px] hover:text-foreground",
              isOpen ? "text-foreground" : "text-muted-foreground"
            )}
          >
            <Files size={11} /> Decide files
            <ChevronDown size={11} className={cn("transition-transform", isOpen && "rotate-180")} />
          </button>
        )}
        {group.fileCount > 1 && !isAmbiguous && (
          <button
            type="button"
            onClick={() => setPerFile((open) => !open)}
            aria-expanded={perFile}
            className={cn(
              "ml-auto flex items-center gap-1 text-[11px] hover:text-foreground",
              perFile ? "text-foreground" : "text-muted-foreground"
            )}
            title="Decide file by file -- for a name that may mean different people in different files"
          >
            <Files size={11} /> Decide per file
          </button>
        )}
        <Link
          href={mentionSearchHref(group.normalizedValue, datasetId)}
          className={cn(
            "flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground",
            group.fileCount > 1 || isAmbiguous ? "" : "ml-auto"
          )}
          title="Open every mention of this name in its text -- fix spans or resolve one by one"
        >
          <TextSearch size={11} /> Review in text
        </Link>
      </p>
      {group.sampleContext && (
        <SampleContext context={group.sampleContext} names={[group.sampleSurface, group.surface]} />
      )}

      {group.resolutions.length > 0 && !isAmbiguous && (
        <>
          <p className="mt-2 text-[11px] font-medium text-muted-foreground">Suggested resolution</p>
          <ul className="mt-1 space-y-1.5">
            {group.resolutions.map((r, index) => (
              <ResolutionRow
                key={r.id}
                resolution={r}
                primary={index === 0}
                disabled={busy}
                onAccept={() => decide.mutate({ matchId: r.id, status: "confirmed" }, done)}
                onReject={() => decide.mutate({ matchId: r.id, status: "rejected" }, done)}
              />
            ))}
          </ul>
        </>
      )}

      {!!group.elsewhere?.length && !isAmbiguous && (
        <>
          <p className="mt-2 text-[11px] font-medium text-muted-foreground">Same name in other datasets</p>
          <ul className="mt-1 space-y-1.5">
            {group.elsewhere.map((other) => (
              <li key={other.entityId} className="flex items-center gap-2 text-xs">
                <Link
                  href={`/entities/${other.entityId}`}
                  className="truncate font-medium text-foreground hover:underline"
                >
                  {other.displayName}
                </Link>
                <span className="truncate text-[11px] text-muted-foreground">{other.datasetNames.join(", ")}</span>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  className="ml-auto h-7 shrink-0 text-[11px]"
                  onClick={() =>
                    create.mutate(
                      {
                        datasetId,
                        normalizedValue: group.normalizedValue,
                        entityType: other.entityType,
                        entityId: other.entityId,
                      },
                      done
                    )
                  }
                >
                  {other.entityType === "person" ? "Same person" : "Same one"}
                </Button>
              </li>
            ))}
          </ul>
        </>
      )}

      {perFile && <NameGroupFiles group={group} onDecided={onDecided} />}

      <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-2">
        {perFile && !isAmbiguous && (
          <span className="w-full text-[11px] text-muted-foreground">For every remaining file at once:</span>
        )}
        {!isAmbiguous && (
          <>
            <LinkToEntity
              datasetId={datasetId}
              surface={group.surface}
              pinned={pinnedSuggestions(group)}
              disabled={busy}
              onPick={(entityId, entityType) =>
                create.mutate({ datasetId, normalizedValue: group.normalizedValue, entityType, entityId }, done)
              }
            />
            <span className="ml-1 text-[11px] text-muted-foreground">New entity:</span>
            {CREATE_TYPES.map(({ type, label, Icon }) => (
              <Button
                key={type}
                size="sm"
                variant={!group.resolutions.length && suggestedType === type ? "default" : "outline"}
                disabled={busy}
                onClick={() =>
                  create.mutate(
                    {
                      datasetId,
                      normalizedValue: group.normalizedValue,
                      entityType: type,
                      displayName: group.surface,
                    },
                    done
                  )
                }
                className="h-7 gap-1 text-[11px]"
              >
                <Icon size={12} />
                {label}
              </Button>
            ))}
          </>
        )}
        <div className="ml-auto" />
        <EditNameGroupName group={group} disabled={busy} onDone={onDecided} />
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          onClick={() =>
            ambiguity.mutate({ datasetId, normalizedValue: group.normalizedValue, isAmbiguous: !isAmbiguous }, done)
          }
          className="h-7 gap-1 px-2 text-[11px] text-muted-foreground"
          title={
            isAmbiguous
              ? "Put it back in the queue to resolve it name-wide"
              : "Could be several entities: leave it unresolved, suggestions kept"
          }
        >
          {isAmbiguous ? (
            <>
              <RotateCcw size={12} /> Reopen
            </>
          ) : (
            <>
              <Shuffle size={12} /> Ambiguous
            </>
          )}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          onClick={() => dismiss.mutate({ datasetId, normalizedValue: group.normalizedValue }, done)}
          className="h-7 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
        >
          <X size={12} /> Not an entity
        </Button>
      </div>
    </li>
  );
}

const FILES_PAGE_SIZE = 10;

/**
 * Per-file decisions for one name: each file says which entity the name means *there*. A surname
 * like `Wexley` can be Greg Wexley in one email and Zoe Wexley in the next. Files that name exactly
 * one such person in full are decided together per person; the rest are listed one by one, the full
 * names already resolved in each file offered first. A choice never carries over to other files.
 */
function NameGroupFiles({ group, onDecided }: { group: UnresolvedNameGroup; onDecided?: () => void }) {
  const [page, setPage] = useState(1);
  const key = { datasetId: group.datasetId, normalizedValue: group.normalizedValue };
  const people = useNameGroupNamedPeople(key, true);
  const { data, isFetching, isLoading } = useNameGroupFiles({ ...key, unclaimed: true, page }, true);
  const [previewFileId, setPreviewFileId] = useState<string | null>(null);
  const files = data?.data ?? [];
  const [shownPersonId, setShownPersonId] = useState<string | null>(null);
  const attach = useResolveNameGroup();
  const dismiss = useDismissNameGroup();
  const busy = attach.isPending || dismiss.isPending;
  const named = people.data ?? [];
  // a per-file choice decides the whole name only when it covers every file still open
  const remaining = (data?.total ?? 0) + named.reduce((n, person) => n + person.fileIds.length, 0);
  const afterFiles = (fileIds: string[]) => ({
    onSuccess: () => {
      if (fileIds.length >= remaining) onDecided?.();
    },
  });
  const suggested = group.resolutions.map((r) => ({
    entityId: r.entityId,
    displayName: r.entityName ?? r.entityId.slice(0, 8),
    entityType: (r.entityType as EntityType | undefined) ?? "person",
  }));

  const resolveFiles = (fileIds: string[], entityId: string, entityType: EntityType) =>
    attach.mutate({ ...key, entityType, entityId, fileIds }, afterFiles(fileIds));
  const dismissFiles = (fileIds: string[]) => dismiss.mutate({ ...key, fileIds }, afterFiles(fileIds));

  if (isLoading || people.isPending) {
    return (
      <p className="mt-2 flex items-center gap-1.5 text-[11px] text-muted-foreground">
        <Loader2 size={11} className="animate-spin" /> Loading files…
      </p>
    );
  }
  const total = data?.total ?? 0;

  return (
    <div className="mt-2 space-y-2">
      {named.length > 0 && (
        <div className="rounded-md border border-border/60 bg-muted/20 p-2">
          <p className="text-[11px] text-muted-foreground">
            Named in full — in these files, only one person the name could stand for is named:
          </p>
          <ul className="mt-1.5 divide-y divide-border/50">
            {named.map((person) => (
              <li key={person.entityId} className="py-1.5 text-[11px]">
                <div className="flex items-center gap-2">
                  <User size={12} className={cn("shrink-0", ENTITY_TYPE_META.person.textClass)} />
                  <Link
                    href={`/entities/${person.entityId}`}
                    className="truncate font-medium text-foreground hover:underline"
                  >
                    {person.displayName}
                  </Link>
                  <button
                    type="button"
                    onClick={() => setShownPersonId(shownPersonId === person.entityId ? null : person.entityId)}
                    className="flex shrink-0 items-center gap-1 text-muted-foreground hover:text-foreground"
                    title="Check these files before linking them"
                  >
                    {person.fileIds.length.toLocaleString()} file{person.fileIds.length === 1 ? "" : "s"}
                    <ChevronDown
                      size={11}
                      className={cn("transition-transform", shownPersonId === person.entityId && "rotate-180")}
                    />
                  </button>
                  <Button
                    size="sm"
                    disabled={busy}
                    onClick={() => resolveFiles(person.fileIds, person.entityId, "person")}
                    className="ml-auto h-6 gap-1 px-2 text-[11px]"
                  >
                    <Check size={11} /> Link in{" "}
                    {person.fileIds.length === 1
                      ? "this file"
                      : `these ${person.fileIds.length.toLocaleString()} files`}
                  </Button>
                </div>
                {shownPersonId === person.entityId && (
                  <NamedPersonFiles
                    group={group}
                    entityId={person.entityId}
                    busy={busy}
                    onDismiss={(fileId) => dismissFiles([fileId])}
                  />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {total > 0 && (
        <div className="rounded-md border border-border/60 bg-muted/20 p-2">
          <p className="text-[11px] text-muted-foreground">
            {named.length > 0 ? `Other files (${total.toLocaleString()}) — ` : ""}each choice applies to that file only.
            Full names already resolved in a file are offered first.
          </p>
          <ul className="mt-1.5 divide-y divide-border/50">
            {data?.data.map((file) => {
              const inFile = new Set(file.namedPeople.map((p) => p.entityId));
              const others = suggested.filter((s) => !inFile.has(s.entityId));
              return (
                <li key={file.fileId} className="py-1.5">
                  <FileRowSummary file={file} surface={group.surface} onPreview={() => setPreviewFileId(file.fileId)} />
                  <div className="mt-1 flex flex-wrap items-center gap-1">
                    {file.namedPeople.map((p) => (
                      <Button
                        key={p.entityId}
                        size="sm"
                        disabled={busy}
                        onClick={() => resolveFiles([file.fileId], p.entityId, "person")}
                        className="h-6 gap-1 px-2 text-[11px]"
                        title="Named in full in this file"
                      >
                        <Check size={11} /> {p.displayName}
                      </Button>
                    ))}
                    {others.map((s) => (
                      <Button
                        key={s.entityId}
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => resolveFiles([file.fileId], s.entityId, s.entityType)}
                        className="h-6 px-2 text-[11px]"
                      >
                        {s.displayName}
                      </Button>
                    ))}
                    <LinkToEntity
                      datasetId={group.datasetId}
                      surface={group.surface}
                      disabled={busy}
                      label="Other entity…"
                      compact
                      onPick={(entityId, entityType) => resolveFiles([file.fileId], entityId, entityType)}
                    />
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => dismissFiles([file.fileId])}
                      className="ml-auto h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
                    >
                      <X size={11} /> Not an entity here
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
          <NameGroupFilePreview files={files} fileId={previewFileId} onChange={setPreviewFileId} />
          {total > FILES_PAGE_SIZE && (
            <Pagination
              currentPage={page}
              totalItems={total}
              itemsPerPage={FILES_PAGE_SIZE}
              onPageChange={setPage}
              isLoading={isFetching}
            />
          )}
        </div>
      )}
    </div>
  );
}

function ResolutionRow({
  resolution,
  primary,
  disabled,
  onAccept,
  onReject,
}: {
  resolution: EntityMatch;
  primary: boolean;
  disabled?: boolean;
  onAccept: () => void;
  onReject: () => void;
}) {
  const meta = resolution.entityType ? ENTITY_TYPE_META[resolution.entityType as EntityType] : undefined;
  const features = (resolution.explanation?.features ?? [])
    .filter((f) => f.level !== "none")
    .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));
  const autoCreated = resolution.entityIsProvisional === true;
  const pendingMerges = resolution.entityPendingMergeCount ?? 0;
  const pct = Math.round(resolution.similarityScore * 100);

  return (
    <li className={cn("rounded-md border p-2", primary ? "border-input bg-card shadow-xs" : "border-border/50")}>
      <div className="flex items-center gap-2 text-xs">
        {meta?.Icon && <meta.Icon size={13} className={cn("shrink-0", meta.textClass)} aria-hidden />}
        <Link
          href={`/entities/${resolution.entityId}`}
          className="truncate font-medium text-foreground hover:underline"
          title="Open this entity"
        >
          {resolution.entityName ?? resolution.entityId.slice(0, 8)}
        </Link>
        {meta && <span className="shrink-0 text-[11px] text-muted-foreground">{meta.label}</span>}
        {autoCreated && (
          <AutoCreatedBadge title="Auto-created by the resolver and not verified yet — check it on the Verify tab" />
        )}
        <span className="ml-auto shrink-0 text-[11px] tabular-nums text-muted-foreground">{pct}%</span>
        <Button size="sm" disabled={disabled} onClick={onAccept} className="h-6 gap-1 px-2 text-[11px]">
          <Check size={11} /> Accept
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={disabled}
          onClick={onReject}
          className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
        >
          <X size={11} /> Reject
        </Button>
      </div>
      {features.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {features.map((f) => (
            <FeatureChip key={f.name} feature={f} />
          ))}
        </div>
      )}
      {autoCreated && pendingMerges > 0 && (
        <p className="mt-1.5 flex items-center gap-1 text-[11px] text-annotation">
          <TriangleAlert size={11} className="shrink-0" />
          This entity may duplicate {pendingMerges} other
          {pendingMerges === 1 ? "" : "s"} —{" "}
          <Link href={`/entities/${resolution.entityId}`} className="font-medium hover:underline">
            review the merge first
          </Link>
        </p>
      )}
    </li>
  );
}

/** A name's suggested entities, offered first when linking it by hand. */
function pinnedSuggestions(group: UnresolvedNameGroup): PinnedEntity[] {
  return group.resolutions.map((r) => ({
    id: r.entityId,
    displayName: r.entityName ?? r.entityId.slice(0, 8),
    entityType: (r.entityType as EntityType | undefined) ?? "person",
    isProvisional: r.entityIsProvisional === true,
  }));
}

/** "Link to existing entity…": the Entities page's own search (most-mentioned first), the name typed in. */
function LinkToEntity({
  datasetId,
  surface,
  pinned,
  disabled,
  label = "Link to existing entity…",
  compact,
  onPick,
}: {
  /** the name group's dataset -- resolution runs per dataset */
  datasetId: string;
  surface: string;
  pinned?: PinnedEntity[];
  disabled?: boolean;
  label?: string;
  compact?: boolean;
  onPick: (entityId: string, entityType: EntityType) => void;
}) {
  return (
    <EntityPicker
      datasetIds={[datasetId]}
      entityTypes={LINKABLE_TYPES}
      initialQuery={surface.trim().slice(0, 80)}
      pinned={pinned}
      disabled={disabled}
      align="start"
      onSelect={(entityId, _name, entityType) => onPick(entityId, entityType)}
      trigger={
        <Button
          size="sm"
          variant="outline"
          disabled={disabled}
          className={cn("gap-1 text-[11px]", compact ? "h-6 px-2" : "h-7")}
        >
          <Link2 size={compact ? 11 : 12} />
          {label}
          <ChevronDown size={compact ? 11 : 12} className="opacity-50" />
        </Button>
      }
    />
  );
}

/** One file of a name group: filename (file page), mention count, Preview (dialog), Fix span (text editor), and the context. */
function FileRowSummary({ file, surface, onPreview }: { file: NameGroupFile; surface: string; onPreview: () => void }) {
  return (
    <>
      <p className="flex items-center gap-2 text-[11px]">
        <Link href={`/files/${file.fileId}`} className="truncate font-medium text-foreground hover:underline">
          {file.filename ?? file.fileId.slice(0, 8)}
        </Link>
        {file.mentionCount > 1 && <span className="shrink-0 text-muted-foreground">{file.mentionCount} mentions</span>}
        <button
          type="button"
          onClick={onPreview}
          className="ml-auto flex shrink-0 items-center gap-1 text-muted-foreground hover:text-foreground"
          title="Preview the file"
        >
          <Eye size={11} /> Preview
        </button>
        {file.startOffset != null && (
          <Link
            href={`/files/${file.fileId}?focus=${file.startOffset}`}
            target="_blank"
            rel="noreferrer"
            className="flex shrink-0 items-center gap-1 text-muted-foreground hover:text-foreground"
            title="Open the mention in its text (new tab) to move its span, e.g. a first name left out"
          >
            <TextCursorInput size={11} /> Fix span
          </Link>
        )}
      </p>
      {file.context && <SampleContext context={file.context} names={[file.surface, surface]} />}
    </>
  );
}

/** The app's file viewer dialog over a list of name-group files, stepping through them. */
function NameGroupFilePreview({
  files,
  fileId,
  onChange,
}: {
  files: NameGroupFile[];
  fileId: string | null;
  onChange: (fileId: string | null) => void;
}) {
  const index = files.findIndex((f) => f.fileId === fileId);
  const { data: file } = useFile(index >= 0 ? files[index].fileId : undefined);
  return (
    <FileViewerDialog
      file={file && index >= 0 ? { ...file, type: "file" } : null}
      isOpen={index >= 0}
      onOpenChange={(open) => !open && onChange(null)}
      hasPrev={index > 0}
      hasNext={index >= 0 && index < files.length - 1}
      onPrev={() => onChange(files[index - 1]?.fileId ?? null)}
      onNext={() => onChange(files[index + 1]?.fileId ?? null)}
    />
  );
}

/** The files where one person is the only one named in full, to check before linking them all. */
function NamedPersonFiles({
  group,
  entityId,
  busy,
  onDismiss,
}: {
  group: UnresolvedNameGroup;
  entityId: string;
  busy: boolean;
  onDismiss: (fileId: string) => void;
}) {
  const [page, setPage] = useState(1);
  const [previewFileId, setPreviewFileId] = useState<string | null>(null);
  const { data, isFetching } = useNameGroupFiles(
    { datasetId: group.datasetId, normalizedValue: group.normalizedValue, namedEntityId: entityId, page },
    true
  );
  const files = data?.data ?? [];
  return (
    <div className={cn("mt-1.5 ml-5 rounded-md border border-border/50 bg-card/60 px-2", isFetching && "opacity-60")}>
      {!data && <p className="py-2 text-muted-foreground">Loading files…</p>}
      <ul className="divide-y divide-border/50">
        {files.map((file) => (
          <li key={file.fileId} className="py-1.5">
            <FileRowSummary file={file} surface={group.surface} onPreview={() => setPreviewFileId(file.fileId)} />
            <div className="mt-1 flex justify-end">
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => onDismiss(file.fileId)}
                className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
              >
                <X size={11} /> Not an entity here
              </Button>
            </div>
          </li>
        ))}
      </ul>
      {(data?.total ?? 0) > FILES_PAGE_SIZE && (
        <Pagination
          currentPage={page}
          totalItems={data?.total ?? 0}
          itemsPerPage={FILES_PAGE_SIZE}
          onPageChange={setPage}
          isLoading={isFetching}
        />
      )}
      <NameGroupFilePreview files={files} fileId={previewFileId} onChange={setPreviewFileId} />
    </div>
  );
}

function SampleContext({ context, names }: { context: string; names: (string | null | undefined)[] }) {
  const snippet = snippetAround(context, names);
  return (
    <p className="mt-1 line-clamp-2 text-[11px] text-muted-foreground [overflow-wrap:anywhere]">
      {snippet ? (
        <>
          {snippet.before}
          <mark className="rounded-sm bg-annotation/25 px-0.5 font-medium text-foreground box-decoration-clone">
            {snippet.name}
          </mark>
          {snippet.after}
        </>
      ) : (
        context
      )}
    </p>
  );
}

/** Select names on this page and decide them together: each to its own new entity, all to one entity, or not entities. */
function SelectionBar({
  groups,
  selected,
  onSelectAll,
  onDone,
}: {
  groups: UnresolvedNameGroup[];
  selected: Map<string, UnresolvedNameGroup>;
  onSelectAll: (checked: boolean) => void;
  onDone: () => void;
}) {
  const resolve = useResolveNameGroups();
  const dismiss = useDismissNameGroups();
  const accept = useResolveMatchesBatch();
  const busy = resolve.isPending || dismiss.isPending || accept.isPending;
  const chosen = [...selected.values()];
  const keys = chosen.map((g) => ({
    datasetId: g.datasetId,
    normalizedValue: g.normalizedValue,
    displayName: g.surface,
  }));
  const suggested = chosen.filter((g) => g.resolutions.length > 0);
  const datasetIds = new Set(chosen.map((g) => g.datasetId));
  const allChecked = groups.length > 0 && selected.size === groups.length;
  const done = { onSuccess: onDone };
  const names = (n: number) => `${n} name${n === 1 ? "" : "s"}`;

  return (
    <div className="sticky top-0 z-10 flex flex-wrap items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 shadow-sm">
      <Checkbox
        checked={allChecked ? true : selected.size > 0 ? "indeterminate" : false}
        onCheckedChange={(checked) => onSelectAll(checked === true)}
        aria-label="Select every name on this page"
      />
      <span className="text-[11px] text-muted-foreground">
        {selected.size ? `${names(selected.size)} selected` : "Select names to decide them together"}
      </span>
      {selected.size > 0 && (
        <>
          {suggested.length > 0 && (
            <Button
              size="sm"
              disabled={busy}
              className="h-7 gap-1 text-[11px]"
              title="Accept each selected name's top suggested entity"
              onClick={() =>
                accept.mutate(
                  {
                    decisions: suggested.map((g) => ({
                      matchId: g.resolutions[0].id,
                      status: "confirmed",
                    })),
                  },
                  done
                )
              }
            >
              <Check size={12} /> Accept {suggested.length} suggestion
              {suggested.length === 1 ? "" : "s"}
            </Button>
          )}
          <span className="ml-1 text-[11px] text-muted-foreground">New entity for each:</span>
          {CREATE_TYPES.map(({ type, label, Icon }) => (
            <Button
              key={type}
              size="sm"
              variant="outline"
              disabled={busy}
              className="h-7 gap-1 text-[11px]"
              onClick={() => resolve.mutate({ groups: keys, entityType: type }, done)}
            >
              <Icon size={12} />
              {label}
            </Button>
          ))}
          {datasetIds.size === 1 && (
            <LinkToEntity
              datasetId={chosen[0].datasetId}
              surface={chosen[0].surface}
              disabled={busy}
              label="Link all to one entity…"
              onPick={(entityId, entityType) => resolve.mutate({ groups: keys, entityType, entityId }, done)}
            />
          )}
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            className="h-7 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
            onClick={() => dismiss.mutate(keys, done)}
          >
            <X size={12} /> Not entities
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            className="ml-auto h-7 px-2 text-[11px] text-muted-foreground"
            onClick={onDone}
          >
            Clear selection
          </Button>
        </>
      )}
    </div>
  );
}
