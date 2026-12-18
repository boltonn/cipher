"use client";

import {
  AddFilterMenu,
  ClearFilters,
  FilterBar,
  type FilterOption,
  FilterPill,
  FilterTree,
  type FilterTreeNode,
  treeSummary,
} from "@/components/filter-group";
import { Calendar } from "@/components/ui/calendar";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { InvalidateEntityDialog } from "@/features/entities/components/invalidate-entity-dialog";
import { useEntity } from "@/features/entities/hooks/use-entities";
import { SELECTOR_TYPE_LABELS } from "@/features/entities/types";
import type { MentionProvenance, SelectorType } from "@/features/entities/types";
import { filetypeTree } from "@/features/files/lib/filetype-tree";
import { cn } from "@/lib/utils";
import { format } from "date-fns";
import {
  Ban,
  CalendarDays,
  ChevronDown,
  Database,
  ExternalLink,
  FolderTree,
  Hash,
  Languages,
  Paperclip,
  Send,
  Shapes,
  TextQuote,
  UserRound,
  Users,
  X,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { useFiletypeFacets } from "../hooks/use-filetype-facets";
import { useLanguageFacets } from "../hooks/use-language-facets";
import { useSourceFacets } from "../hooks/use-source-facets";
import type { FoundIn, SearchFilters } from "../types";
import { LanguageFilter } from "./language-filter";
import { SourceFilter } from "./source-filter";

interface SearchFiltersBarProps {
  /** the page's dataset scope -- entity suggestions and facet counts come from these */
  datasetIds: string[];
  filters: SearchFilters;
  onFiltersChange: (filters: SearchFilters) => void;
}

type EntityFilterKey = "entityIds" | "sentFrom" | "sentTo";

const ENTITY_FILTERS: {
  key: EntityFilterKey;
  label: string;
  Icon: typeof Users;
  placeholder: string;
  title: string;
}[] = [
  {
    key: "entityIds",
    label: "Mentions",
    Icon: Users,
    placeholder: "Entity or text",
    title: "Files that mention every one of these -- an entity, or a mention value like an IP or a name",
  },
  {
    key: "sentFrom",
    label: "From",
    Icon: UserRound,
    placeholder: "Person, org or address",
    title: "Emails sent by any of these (person, org or address)",
  },
  {
    key: "sentTo",
    label: "To",
    Icon: Send,
    placeholder: "Person, org or address",
    title: "Emails sent to / cc / bcc any of these",
  },
];

/** Filters behind "+ Filter": shown as pills only once set or added. */
type OptionalFilter = "attachments" | "foundIn" | "languages" | "source";

const FOUND_IN_NODES: FilterTreeNode[] = [
  { value: "topLevel", label: "Top level", title: "Loose in the dataset, not inside another file" },
  { value: "emailAttachment", label: "Email attachment", title: "Attached to an email" },
  { value: "archiveMember", label: "Archive member", title: "Unpacked from a zip, tar, 7z, ..." },
];

export function EntityName({ entityId }: { entityId: string }) {
  const { data: entity } = useEntity(entityId);
  return <>{entity?.displayName ?? "…"}</>;
}

/** An entity filter chip; its menu opens the entity or marks it invalid (junk extractions like "1"). */
function EntityChip({ entityId, onRemove }: { entityId: string; onRemove: () => void }) {
  const { data: entity } = useEntity(entityId);
  const [isInvalidateOpen, setInvalidateOpen] = useState(false);
  const meta = entity ? ENTITY_TYPE_META[entity.entityType] : undefined;

  return (
    <span className="flex h-7 items-center rounded-md bg-annotation/10 text-xs font-medium text-annotation">
      <DropdownMenu>
        <DropdownMenuTrigger className="flex h-full min-w-0 items-center gap-1.5 rounded-l-md pl-2 pr-1 hover:bg-annotation/15">
          {meta && <meta.Icon className="h-3 w-3 shrink-0" />}
          <span className="truncate">{entity?.displayName ?? "Entity"}</span>
          <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="text-xs">
          <DropdownMenuItem asChild>
            <Link href={`/entities/${entityId}`}>
              <ExternalLink className="h-3.5 w-3.5" /> Open entity
            </Link>
          </DropdownMenuItem>
          {entity && (entity.entityType !== "person" || entity.isProvisional) && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" onSelect={() => setInvalidateOpen(true)}>
                <Ban className="h-3.5 w-3.5" /> Mark invalid…
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <button
        type="button"
        aria-label="Remove filter"
        onClick={onRemove}
        className="flex h-full items-center rounded-r-md px-1.5 hover:bg-annotation/15"
      >
        <X className="h-3 w-3" />
      </button>
      {entity && (
        <InvalidateEntityDialog
          entity={entity}
          open={isInvalidateOpen}
          onOpenChange={setInvalidateOpen}
          onDone={onRemove}
        />
      )}
    </span>
  );
}

const MENTION_WHERE: {
  key: string;
  label: string;
  title: string;
  provenance?: MentionProvenance[];
}[] = [
  { key: "any", label: "Anywhere", title: "Body text, email headers or other metadata" },
  { key: "text", label: "In text", title: "Written in the body", provenance: ["text", "pattern"] },
  { key: "header", label: "In headers", title: "Email From / To / Cc / Bcc", provenance: ["emailHeader"] },
  {
    key: "metadata",
    label: "In metadata",
    title: "Other structured fields (vCard, document properties)",
    provenance: ["metadata"],
  },
];

export function mentionWhere(provenance: MentionProvenance[] | undefined) {
  return MENTION_WHERE.find((w) => w.provenance?.join() === provenance?.join()) ?? MENTION_WHERE[0];
}

/** A mention-value filter chip -- every mention of the value, resolved to an entity or not. */
function MentionValueChip({ value, onRemove }: { value: string; onRemove: () => void }) {
  return (
    <span className="flex h-7 items-center gap-1.5 rounded-md border border-dashed border-annotation/50 bg-annotation/10 pl-2 text-xs font-medium text-annotation">
      <TextQuote className="h-3 w-3 shrink-0" />
      <span className="max-w-40 truncate">“{value}”</span>
      <button
        type="button"
        aria-label="Remove filter"
        onClick={onRemove}
        className="flex h-full items-center rounded-r-md px-1.5 hover:bg-annotation/15"
      >
        <X className="h-3 w-3" />
      </button>
    </span>
  );
}

/** The first of a filter's picks by name, then "+N". */
function picksSummary(ids: string[], values: string[]): ReactNode {
  const total = ids.length + values.length;
  if (!total) return undefined;
  const first = ids.length ? <EntityName entityId={ids[0]} /> : `“${values[0]}”`;
  return (
    <>
      {first}
      {total > 1 && ` +${total - 1}`}
    </>
  );
}

const day = (iso: string) => format(new Date(iso), "MMM d, yyyy");

function dateSummary(from?: string, to?: string) {
  if (from && to) return `${day(from)} – ${day(to)}`;
  if (from) return `from ${day(from)}`;
  if (to) return `until ${day(to)}`;
  return undefined;
}

/** Type, people, date and the "+ Filter" ones (attachments, where found, language, from the data) -- one pill each. */
export function SearchFiltersBar({ datasetIds, filters, onFiltersChange }: SearchFiltersBarProps) {
  const [added, setAdded] = useState<OptionalFilter[]>([]);
  const { data: typeFacets = [] } = useFiletypeFacets(datasetIds);
  const { data: attachmentFacets = [] } = useFiletypeFacets(datasetIds, { attachments: true });
  const { data: languageFacets = [] } = useLanguageFacets(datasetIds);
  const { data: sourceFacets } = useSourceFacets(datasetIds);
  const typeNodes = filetypeTree(typeFacets);
  const attachmentNodes = filetypeTree(attachmentFacets);
  const selectorType = filters.selectorTypes?.[0] as SelectorType | undefined;
  const mentionValues = filters.mentionValues ?? [];

  const set = (next: Partial<SearchFilters>) => onFiltersChange({ ...filters, ...next });
  const setIds = (key: EntityFilterKey, next: string[]) => set({ [key]: next.length ? next : undefined });
  const setMentionValues = (next: string[]) =>
    set({
      mentionValues: next.length ? next : undefined,
      mentionProvenance: next.length ? filters.mentionProvenance : undefined,
    });

  const isSet: Record<OptionalFilter, boolean> = {
    attachments: filters.hasAttachments !== undefined,
    foundIn: !!filters.foundIn?.length,
    languages: !!filters.languages?.length,
    source: !!(
      filters.sourceTags?.length ||
      filters.excludeSourceTags?.length ||
      filters.messageStates?.length ||
      filters.excludeMessageStates?.length
    ),
  };
  const isAvailable: Record<OptionalFilter, boolean> = {
    attachments: attachmentFacets.length > 0,
    foundIn: true,
    languages: languageFacets.length > 1,
    source: !!(sourceFacets?.sourceTags.length || sourceFacets?.messageStates.length),
  };
  const shown = (key: OptionalFilter) => isSet[key] || added.includes(key);
  const optionalOptions: FilterOption<OptionalFilter>[] = (
    [
      { value: "attachments", label: "Attachments", Icon: Paperclip },
      { value: "foundIn", label: "Found", Icon: FolderTree },
      { value: "languages", label: "Language", Icon: Languages },
      { value: "source", label: "From the data", Icon: Database },
    ] as FilterOption<OptionalFilter>[]
  ).filter((option) => !shown(option.value) && isAvailable[option.value]);
  const justAdded = (key: OptionalFilter) => added.at(-1) === key && !isSet[key];
  const drop = (key: OptionalFilter) => setAdded(added.filter((other) => other !== key));

  const hasAny =
    Object.values(isSet).some(Boolean) ||
    !!(
      filters.filetypeGroups?.length ||
      filters.filetypes?.length ||
      filters.entityIds?.length ||
      mentionValues.length ||
      filters.sentFrom?.length ||
      filters.sentTo?.length ||
      filters.dateFrom ||
      filters.dateTo ||
      selectorType
    );
  const clearAll = () => {
    setAdded([]);
    onFiltersChange({ datasetIds: filters.datasetIds, fileId: filters.fileId, tags: filters.tags });
  };

  const typeSelection = { groups: filters.filetypeGroups ?? [], items: filters.filetypes ?? [] };
  const attachmentSelection = {
    groups: filters.attachmentFiletypeGroups ?? [],
    items: filters.attachmentFiletypes ?? [],
  };
  const attachmentSummary =
    filters.hasAttachments === false
      ? "None"
      : filters.hasAttachments
        ? (treeSummary(attachmentNodes, attachmentSelection) ?? "Any")
        : undefined;
  const selected = filters.dateFrom
    ? { from: new Date(filters.dateFrom), to: filters.dateTo ? new Date(filters.dateTo) : undefined }
    : undefined;

  return (
    <FilterBar className="shrink-0 px-1">
      <FilterPill
        label="Type"
        icon={Shapes}
        summary={treeSummary(typeNodes, typeSelection)}
        onClear={() => set({ filetypeGroups: undefined, filetypes: undefined })}
        menu
      >
        <FilterTree
          nodes={typeNodes}
          selection={typeSelection}
          onChange={({ groups, items }) =>
            set({ filetypeGroups: groups.length ? groups : undefined, filetypes: items.length ? items : undefined })
          }
          heading="Files with searchable text"
        />
      </FilterPill>

      {ENTITY_FILTERS.map(({ key, label, Icon, placeholder, title }) => {
        const ids = filters[key] ?? [];
        const values = key === "entityIds" ? mentionValues : [];
        return (
          <FilterPill
            key={key}
            label={label}
            icon={Icon}
            tone="annotation"
            title={title}
            summary={picksSummary(ids, values)}
            onClear={() =>
              key === "entityIds"
                ? set({ entityIds: undefined, mentionValues: undefined, mentionProvenance: undefined })
                : setIds(key, [])
            }
            contentClassName="w-80"
          >
            <div className="space-y-2 p-2">
              <p className="text-[11px] text-muted-foreground">{title}</p>
              {(ids.length > 0 || values.length > 0) && (
                <div className="flex flex-wrap gap-1.5">
                  {ids.map((id) => (
                    <EntityChip
                      key={id}
                      entityId={id}
                      onRemove={() =>
                        setIds(
                          key,
                          ids.filter((other) => other !== id)
                        )
                      }
                    />
                  ))}
                  {values.map((value) => (
                    <MentionValueChip
                      key={value}
                      value={value}
                      onRemove={() => setMentionValues(values.filter((other) => other !== value))}
                    />
                  ))}
                </div>
              )}
              {values.length > 0 && (
                <div className="flex flex-wrap items-center gap-0.5">
                  {MENTION_WHERE.map((where) => (
                    <button
                      key={where.key}
                      type="button"
                      title={where.title}
                      onClick={() => set({ mentionProvenance: where.provenance })}
                      className={cn(
                        "flex h-7 items-center rounded-md px-2 text-xs font-medium transition-colors",
                        mentionWhere(filters.mentionProvenance).key === where.key
                          ? "bg-annotation/10 text-annotation"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                    >
                      {where.label}
                    </button>
                  ))}
                </div>
              )}
              <EntityPicker
                datasetIds={datasetIds.length ? datasetIds : undefined}
                placeholder={ids.length || values.length ? (key === "entityIds" ? "And also…" : "Or…") : placeholder}
                className="h-8 w-full"
                excludeIds={ids}
                excludeTexts={key === "entityIds" ? values : undefined}
                onSelect={(id) => !ids.includes(id) && setIds(key, [...ids, id])}
                onSelectText={
                  key === "entityIds"
                    ? (text) => !values.includes(text) && setMentionValues([...values, text])
                    : undefined
                }
              />
            </div>
          </FilterPill>
        );
      })}

      <FilterPill
        label="Date"
        icon={CalendarDays}
        summary={dateSummary(filters.dateFrom, filters.dateTo)}
        onClear={() => set({ dateFrom: undefined, dateTo: undefined })}
        contentClassName="w-auto"
      >
        <Calendar
          mode="range"
          captionLayout="dropdown"
          numberOfMonths={2}
          selected={selected}
          onSelect={(range) => set({ dateFrom: range?.from?.toISOString(), dateTo: range?.to?.toISOString() })}
          className="rounded-md border-none"
        />
      </FilterPill>

      {shown("attachments") && (
        <FilterPill
          label="Attachments"
          icon={Paperclip}
          summary={attachmentSummary}
          onClear={() => {
            drop("attachments");
            set({ hasAttachments: undefined, attachmentFiletypeGroups: undefined, attachmentFiletypes: undefined });
          }}
          defaultOpen={justAdded("attachments")}
          menu
        >
          <DropdownMenuCheckboxItem
            checked={
              filters.hasAttachments === true && !attachmentSelection.groups.length && !attachmentSelection.items.length
            }
            onCheckedChange={(checked) =>
              set({
                hasAttachments: checked ? true : undefined,
                attachmentFiletypeGroups: undefined,
                attachmentFiletypes: undefined,
              })
            }
            onSelect={(event) => event.preventDefault()}
            title="Images the email body shows don't count"
            className="text-xs"
          >
            <Paperclip size={12} className="text-muted-foreground" />
            Has attachments
          </DropdownMenuCheckboxItem>
          <DropdownMenuCheckboxItem
            checked={filters.hasAttachments === false}
            onCheckedChange={(checked) =>
              set({
                hasAttachments: checked ? false : undefined,
                attachmentFiletypeGroups: undefined,
                attachmentFiletypes: undefined,
              })
            }
            onSelect={(event) => event.preventDefault()}
            className="text-xs"
          >
            <Ban size={12} className="text-muted-foreground" />
            No attachments
          </DropdownMenuCheckboxItem>
          <DropdownMenuSeparator />
          <FilterTree
            nodes={attachmentNodes}
            selection={attachmentSelection}
            onChange={({ groups, items }) =>
              set({
                hasAttachments: groups.length || items.length ? true : undefined,
                attachmentFiletypeGroups: groups.length ? groups : undefined,
                attachmentFiletypes: items.length ? items : undefined,
              })
            }
            heading="With an attachment of type"
            footer={false}
          />
        </FilterPill>
      )}

      {shown("foundIn") && (
        <FilterPill
          label="Found"
          icon={FolderTree}
          summary={treeSummary(FOUND_IN_NODES, { groups: filters.foundIn ?? [], items: [] })}
          onClear={() => {
            drop("foundIn");
            set({ foundIn: undefined });
          }}
          defaultOpen={justAdded("foundIn")}
          menu
        >
          <FilterTree
            nodes={FOUND_IN_NODES}
            selection={{ groups: filters.foundIn ?? [], items: [] }}
            onChange={({ groups }) => set({ foundIn: groups.length ? (groups as FoundIn[]) : undefined })}
            heading="Where the file was found"
            footer={false}
          />
        </FilterPill>
      )}

      {shown("languages") && (
        <LanguageFilter
          datasetIds={datasetIds}
          filters={filters}
          onFiltersChange={(next) => {
            if (!next.languages) drop("languages");
            onFiltersChange(next);
          }}
          defaultOpen={justAdded("languages")}
        />
      )}

      {shown("source") && (
        <SourceFilter
          datasetIds={datasetIds}
          filters={filters}
          onFiltersChange={onFiltersChange}
          defaultOpen={justAdded("source")}
        />
      )}

      {selectorType && (
        <FilterPill
          label="Selector"
          icon={Hash}
          tone="annotation"
          summary={SELECTOR_TYPE_LABELS[selectorType] ?? selectorType}
          onClear={() => set({ selectorTypes: undefined })}
        >
          <p className="p-3 text-xs text-muted-foreground">
            Only text containing this kind of identifier. Clear it to search everything.
          </p>
        </FilterPill>
      )}

      <AddFilterMenu options={optionalOptions} onAdd={(key) => setAdded([...added.filter((k) => k !== key), key])} />
      {hasAny && <ClearFilters onClear={clearAll} />}
    </FilterBar>
  );
}
