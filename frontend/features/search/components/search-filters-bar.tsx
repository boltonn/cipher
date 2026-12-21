"use client";

import {
  AddFilterMenu,
  ClearFilters,
  FilterBar,
  FilterChoice,
  type FilterOption,
  FilterPill,
  FilterTree,
  type FilterTreeNode,
  treeSummary,
} from "@/components/filter-group";
import { Calendar } from "@/components/ui/calendar";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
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
import type { MentionProvenance } from "@/features/entities/types";
import { entityTypeTree } from "@/features/entities/lib/entity-type-tree";
import { filetypeTree } from "@/features/files/lib/filetype-tree";
import { cn } from "@/lib/utils";
import { format } from "date-fns";
import {
  Ban,
  CalendarDays,
  CheckCheck,
  ChevronDown,
  Database,
  ExternalLink,
  FolderTree,
  Languages,
  Paperclip,
  ScanText,
  Send,
  Shapes,
  TextQuote,
  UserRound,
  Users,
  UsersRound,
  Check,
  X,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { useFiletypeFacets } from "../hooks/use-filetype-facets";
import { useMentionTypeFacets } from "../hooks/use-mention-type-facets";
import { useLanguageFacets } from "../hooks/use-language-facets";
import { useSourceFacets } from "../hooks/use-source-facets";
import { IN_TEXT_PROVENANCE } from "@/features/search/links";
import { FOUND_IN_OPTIONS, type FoundIn, type MentionMatch, type SearchFilters } from "../types";
import { LanguageFilter } from "./language-filter";
import { SourceFilter } from "./source-filter";

interface SearchFiltersBarProps {
  /** the page's dataset scope -- entity suggestions and facet counts come from these */
  datasetIds: string[];
  filters: SearchFilters;
  onFiltersChange: (filters: SearchFilters) => void;
}

type PeopleKey = "entityIds" | "sentFrom" | "sentTo" | "participants";
type ExcludeKey = "excludeEntityIds" | "excludeSentFrom" | "excludeSentTo";

interface PeopleFilterConfig {
  key: PeopleKey;
  /** where an excluded pick goes (Involving has none) */
  excludeKey?: ExcludeKey;
  label: string;
  Icon: typeof Users;
  placeholder: string;
  title: string;
  /** several picks combine as every one (`and`) or any (`or`) */
  joiner: "and" | "or";
}

const PEOPLE_FILTERS: Record<PeopleKey, PeopleFilterConfig> = {
  entityIds: {
    key: "entityIds",
    excludeKey: "excludeEntityIds",
    label: "Mentions",
    Icon: Users,
    placeholder: "Entity or text",
    title: "Files that mention these -- an entity, or a mention value like an IP or a name",
    joiner: "and",
  },
  sentFrom: {
    key: "sentFrom",
    excludeKey: "excludeSentFrom",
    label: "From",
    Icon: UserRound,
    placeholder: "Person, org or address",
    title: "Emails sent by any of these (person, org or address)",
    joiner: "or",
  },
  sentTo: {
    key: "sentTo",
    excludeKey: "excludeSentTo",
    label: "To",
    Icon: Send,
    placeholder: "Person, org or address",
    title: "Emails sent to / cc / bcc any of these",
    joiner: "or",
  },
  participants: {
    key: "participants",
    label: "Involving",
    Icon: UsersRound,
    placeholder: "Person, org or address",
    title: "Emails each of these is on, as sender or recipient -- two people means emails between them",
    joiner: "and",
  },
};

/** Filters behind "+ Filter": shown as pills only once set or added. */
type OptionalFilter = "participants" | "attachments" | "foundIn" | "languages" | "source" | "checked";

const FOUND_IN_NODES: FilterTreeNode[] = FOUND_IN_OPTIONS.map((option) => ({ ...option }));

export function EntityName({ entityId }: { entityId: string }) {
  const { data: entity } = useEntity(entityId);
  return <>{entity?.displayName ?? "…"}</>;
}

const CHIP_TONE = {
  included: "bg-annotation/10 text-annotation",
  excluded: "bg-destructive/10 text-destructive",
};

/** "Exclude instead" / "Include instead" -- a pick's menu item, like a tag filter's negative. */
function FlipItem({ excluded, onFlip }: { excluded: boolean; onFlip?: () => void }) {
  if (!onFlip) return null;
  return (
    <DropdownMenuItem onSelect={onFlip}>
      {excluded ? <Check className="h-3.5 w-3.5" /> : <Ban className="h-3.5 w-3.5" />}
      {excluded ? "Include instead" : "Exclude instead"}
    </DropdownMenuItem>
  );
}

/** An entity filter chip ("not …" when excluded); its menu flips it, opens the entity or marks it invalid. */
function EntityChip({
  entityId,
  excluded = false,
  onFlip,
  onRemove,
}: {
  entityId: string;
  excluded?: boolean;
  onFlip?: () => void;
  onRemove: () => void;
}) {
  const { data: entity } = useEntity(entityId);
  const [isInvalidateOpen, setInvalidateOpen] = useState(false);
  const meta = entity ? ENTITY_TYPE_META[entity.entityType] : undefined;
  const tone = excluded ? CHIP_TONE.excluded : CHIP_TONE.included;

  return (
    <span className={cn("flex h-7 items-center rounded-md text-xs font-medium", tone)}>
      <DropdownMenu>
        <DropdownMenuTrigger className="flex h-full min-w-0 items-center gap-1.5 rounded-l-md pl-2 pr-1 hover:bg-foreground/5">
          {excluded ? <Ban className="h-3 w-3 shrink-0" /> : meta && <meta.Icon className="h-3 w-3 shrink-0" />}
          <span className="truncate">
            {excluded && "not "}
            {entity?.displayName ?? "Entity"}
          </span>
          <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="text-xs">
          <FlipItem excluded={excluded} onFlip={onFlip} />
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
        className="flex h-full items-center rounded-r-md px-1.5 hover:bg-foreground/5"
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
  { key: "text", label: "In text", title: "Written in the body", provenance: IN_TEXT_PROVENANCE },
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

/** A mention-value filter chip -- every mention of the value, resolved to an entity or not ("not …" when excluded). */
function MentionValueChip({
  value,
  excluded = false,
  onFlip,
  onRemove,
}: {
  value: string;
  excluded?: boolean;
  onFlip: () => void;
  onRemove: () => void;
}) {
  return (
    <span
      className={cn(
        "flex h-7 items-center rounded-md border border-dashed text-xs font-medium",
        excluded ? "border-destructive/50" : "border-annotation/50",
        excluded ? CHIP_TONE.excluded : CHIP_TONE.included
      )}
    >
      <DropdownMenu>
        <DropdownMenuTrigger className="flex h-full min-w-0 items-center gap-1.5 rounded-l-md pl-2 pr-1 hover:bg-foreground/5">
          {excluded ? <Ban className="h-3 w-3 shrink-0" /> : <TextQuote className="h-3 w-3 shrink-0" />}
          <span className="max-w-40 truncate">
            {excluded && "not "}“{value}”
          </span>
          <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="text-xs">
          <FlipItem excluded={excluded} onFlip={onFlip} />
        </DropdownMenuContent>
      </DropdownMenu>
      <button
        type="button"
        aria-label="Remove filter"
        onClick={onRemove}
        className="flex h-full items-center rounded-r-md px-1.5 hover:bg-foreground/5"
      >
        <X className="h-3 w-3" />
      </button>
    </span>
  );
}

/** The first pick by name, then "and/or N more"; excluded picks after, as "not …". */
function picksSummary(
  included: { ids: string[]; values: string[] },
  excluded: { ids: string[]; values: string[] },
  joiner: "and" | "or"
): ReactNode {
  const name = ({ ids, values }: { ids: string[]; values: string[] }) =>
    ids.length ? <EntityName entityId={ids[0]} /> : `“${values[0]}”`;
  const inCount = included.ids.length + included.values.length;
  const outCount = excluded.ids.length + excluded.values.length;
  if (!inCount && !outCount) return undefined;
  return (
    <>
      {inCount > 0 && name(included)}
      {inCount > 1 && ` ${joiner} ${inCount - 1} more`}
      {inCount > 0 && outCount > 0 && ", "}
      {outCount > 0 && (
        <span className="text-destructive">
          not {name(excluded)}
          {outCount > 1 && ` +${outCount - 1}`}
        </span>
      )}
    </>
  );
}

const MENTION_MATCH: { value: MentionMatch; label: string; title: string }[] = [
  { value: "all", label: "Every one", title: "Files mentioning all of them (entities in the same passage)" },
  { value: "any", label: "Any of them", title: "Files mentioning at least one of them" },
];

/** A small labelled choice inside a filter popover ("Match: Every one ▾"). */
function ChoiceSelect<T extends string>({
  label,
  title,
  value,
  options,
  onChange,
}: {
  label: string;
  title: string;
  value: T;
  options: { value: T; label: string; title?: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <Select value={value} onValueChange={(next) => onChange(next as T)}>
      <SelectTrigger size="sm" className="h-7 w-full justify-start text-xs [&>svg:last-child]:ml-auto" title={title}>
        <span className="text-muted-foreground">{label}</span>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value} title={option.title} className="text-xs">
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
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
  const { data: mentionTypeFacets = [] } = useMentionTypeFacets(datasetIds);
  const entityTypeNodes = entityTypeTree(mentionTypeFacets);
  const entityTypeSelection = { groups: filters.entityTypes ?? [], items: filters.selectorTypes ?? [] };
  const mentionValues = filters.mentionValues ?? [];

  const set = (next: Partial<SearchFilters>) => onFiltersChange({ ...filters, ...next });
  const isSet: Record<OptionalFilter, boolean> = {
    participants: !!filters.participants?.length,
    attachments: filters.hasAttachments !== undefined,
    foundIn: !!filters.foundIn?.length,
    languages: !!filters.languages?.length,
    checked: filters.isMentionsChecked !== undefined,
    source: !!(
      filters.sourceTags?.length ||
      filters.excludeSourceTags?.length ||
      filters.messageStates?.length ||
      filters.excludeMessageStates?.length
    ),
  };
  const isAvailable: Record<OptionalFilter, boolean> = {
    participants: true,
    attachments: attachmentFacets.length > 0,
    foundIn: true,
    languages: languageFacets.length > 1,
    checked: true,
    source: !!(sourceFacets?.sourceTags.length || sourceFacets?.messageStates.length),
  };
  const shown = (key: OptionalFilter) => isSet[key] || added.includes(key);
  const optionalOptions: FilterOption<OptionalFilter>[] = (
    [
      { value: "participants", label: "Involving", Icon: UsersRound },
      { value: "attachments", label: "Attachments", Icon: Paperclip },
      { value: "foundIn", label: "Source", Icon: FolderTree },
      { value: "languages", label: "Language", Icon: Languages },
      { value: "source", label: "From the data", Icon: Database },
      { value: "checked", label: "Mentions checked", Icon: CheckCheck },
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
      filters.entityGroups?.length ||
      mentionValues.length ||
      filters.sentFrom?.length ||
      filters.sentTo?.length ||
      filters.excludeEntityIds?.length ||
      filters.excludeMentionValues?.length ||
      filters.excludeSentFrom?.length ||
      filters.excludeSentTo?.length ||
      filters.dateFrom ||
      filters.dateTo ||
      filters.entityTypes?.length ||
      filters.selectorTypes?.length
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

  /** Mentions / From / To / Involving: picks (an entity, or quoted text for Mentions) as chips, each flippable to
   * "not …"; Mentions also chooses whether several picks must all match or any. */
  const peoplePill = (config: PeopleFilterConfig, { defaultOpen = false, onDrop = () => {} } = {}) => {
    const { key, excludeKey, label, Icon, placeholder, title } = config;
    const isMentions = key === "entityIds";
    const ids = filters[key] ?? [];
    const outIds = excludeKey ? (filters[excludeKey] ?? []) : [];
    const values = isMentions ? (filters.mentionValues ?? []) : [];
    const outValues = isMentions ? (filters.excludeMentionValues ?? []) : [];
    const listOrNone = (list: string[]) => (list.length ? list : undefined);
    const joiner = isMentions ? (filters.mentionMatch === "any" ? "or" : "and") : config.joiner;
    const setPicks = (next: { ids?: string[]; outIds?: string[]; values?: string[]; outValues?: string[] }) => {
      const patch: Partial<SearchFilters> = {};
      if (next.ids) patch[key] = listOrNone(next.ids);
      if (next.outIds && excludeKey) patch[excludeKey] = listOrNone(next.outIds);
      if (next.values) patch.mentionValues = listOrNone(next.values);
      if (next.outValues) patch.excludeMentionValues = listOrNone(next.outValues);
      const included = (next.ids ?? ids).length + (next.values ?? values).length;
      if (isMentions && !(next.values ?? values).length) patch.mentionProvenance = undefined;
      if (isMentions && included < 2) patch.mentionMatch = undefined;
      set(patch);
    };
    const without = (list: string[], item: string) => list.filter((other) => other !== item);
    const hasPicks = ids.length + values.length + outIds.length + outValues.length > 0;

    return (
      <FilterPill
        key={key}
        label={label}
        icon={Icon}
        tone="annotation"
        title={title}
        summary={picksSummary({ ids, values }, { ids: outIds, values: outValues }, joiner)}
        onClear={() => {
          onDrop();
          setPicks({ ids: [], outIds: [], values: [], outValues: [] });
        }}
        defaultOpen={defaultOpen}
        contentClassName="w-80"
      >
        <div className="space-y-2 p-2">
          <p className="text-[11px] text-muted-foreground">{title}</p>
          {hasPicks && (
            <div className="flex flex-wrap gap-1.5">
              {ids.map((id) => (
                <EntityChip
                  key={id}
                  entityId={id}
                  onFlip={excludeKey ? () => setPicks({ ids: without(ids, id), outIds: [...outIds, id] }) : undefined}
                  onRemove={() => setPicks({ ids: without(ids, id) })}
                />
              ))}
              {values.map((value) => (
                <MentionValueChip
                  key={value}
                  value={value}
                  onFlip={() => setPicks({ values: without(values, value), outValues: [...outValues, value] })}
                  onRemove={() => setPicks({ values: without(values, value) })}
                />
              ))}
              {outIds.map((id) => (
                <EntityChip
                  key={id}
                  entityId={id}
                  excluded
                  onFlip={() => setPicks({ ids: [...ids, id], outIds: without(outIds, id) })}
                  onRemove={() => setPicks({ outIds: without(outIds, id) })}
                />
              ))}
              {outValues.map((value) => (
                <MentionValueChip
                  key={value}
                  value={value}
                  excluded
                  onFlip={() => setPicks({ values: [...values, value], outValues: without(outValues, value) })}
                  onRemove={() => setPicks({ outValues: without(outValues, value) })}
                />
              ))}
            </div>
          )}
          {isMentions && ids.length + values.length > 1 && (
            <ChoiceSelect
              label="Match"
              title="Whether a file must mention every pick, or any one of them"
              value={filters.mentionMatch ?? "all"}
              options={MENTION_MATCH}
              onChange={(mentionMatch) => set({ mentionMatch: mentionMatch === "all" ? undefined : mentionMatch })}
            />
          )}
          {values.length > 0 && (
            <ChoiceSelect
              label="Where"
              title="Where the quoted text must be found"
              value={mentionWhere(filters.mentionProvenance).key}
              options={MENTION_WHERE.map((where) => ({ value: where.key, label: where.label, title: where.title }))}
              onChange={(next) =>
                set({ mentionProvenance: MENTION_WHERE.find((where) => where.key === next)?.provenance })
              }
            />
          )}
          <EntityPicker
            datasetIds={datasetIds.length ? datasetIds : undefined}
            placeholder={hasPicks ? (joiner === "and" ? "And also…" : "Or…") : placeholder}
            className="-mx-2 -mb-2 w-[calc(100%+1rem)] border-t border-border"
            inline
            excludeIds={[...ids, ...outIds]}
            excludeTexts={isMentions ? [...values, ...outValues] : undefined}
            onSelect={(id) => setPicks({ ids: [...ids, id] })}
            onSelectText={isMentions ? (text) => setPicks({ values: [...values, text] }) : undefined}
          />
        </div>
      </FilterPill>
    );
  };

  return (
    <FilterBar className="shrink-0 px-1">
      <FilterPill
        label="File type"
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

      {(["entityIds", "sentFrom", "sentTo"] as const).map((key) => peoplePill(PEOPLE_FILTERS[key]))}

      <FilterPill
        label="Entity type"
        icon={ScanText}
        tone="annotation"
        title="Files whose text mentions any entity of these types -- a person, an organization, a phone number ..."
        summary={treeSummary(entityTypeNodes, entityTypeSelection)}
        onClear={() => set({ entityTypes: undefined, selectorTypes: undefined })}
        menu
      >
        <FilterTree
          nodes={entityTypeNodes}
          selection={entityTypeSelection}
          onChange={({ groups, items }) =>
            set({ entityTypes: groups.length ? groups : undefined, selectorTypes: items.length ? items : undefined })
          }
          heading="Text mentioning any of"
        />
      </FilterPill>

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

      {shown("participants") &&
        peoplePill(PEOPLE_FILTERS.participants, {
          defaultOpen: justAdded("participants"),
          onDrop: () => drop("participants"),
        })}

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
          label="Source"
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

      {shown("checked") && (
        <FilterPill
          label="Mentions"
          icon={CheckCheck}
          tone="annotation"
          summary={
            filters.isMentionsChecked === undefined ? undefined : filters.isMentionsChecked ? "Checked" : "Not checked"
          }
          onClear={() => {
            drop("checked");
            set({ isMentionsChecked: undefined });
          }}
          title="Texts whose mentions an analyst marked checked in the text view"
          defaultOpen={justAdded("checked")}
          menu
        >
          <FilterChoice<"any" | "checked" | "notChecked">
            value={
              filters.isMentionsChecked === undefined ? "any" : filters.isMentionsChecked ? "checked" : "notChecked"
            }
            options={[
              { value: "notChecked", label: "Not checked" },
              { value: "checked", label: "Checked" },
            ]}
            onChange={(value) => set({ isMentionsChecked: value === "checked" })}
          />
        </FilterPill>
      )}

      <AddFilterMenu options={optionalOptions} onAdd={(key) => setAdded([...added.filter((k) => k !== key), key])} />
      {hasAny && <ClearFilters onClear={clearAll} />}
    </FilterBar>
  );
}
