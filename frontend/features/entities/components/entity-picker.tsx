"use client";

import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import type { EntityType } from "@/features/entities/types";
import { useDebounce } from "@/hooks/use-debounce";
import { cn } from "@/lib/utils";
import { BadgeCheck, Check, ChevronsUpDown, Sparkles, TextQuote } from "lucide-react";
import { useState, type ReactNode } from "react";
import { entityLabel } from "@/features/entities/lib/entity-label";

/** An entity offered above the search results (e.g. the resolver's suggestions for a name). */
export interface PinnedEntity {
  id: string;
  displayName: string;
  entityType: EntityType;
  isProvisional?: boolean;
}

interface EntityPickerProps {
  value?: string;
  valueName?: string;
  onSelect: (entityId: string, displayName: string | undefined, entityType: EntityType) => void;
  /** Restrict results to these entity types (e.g. ["organization"]). Empty = any. */
  entityTypes?: EntityType[];
  /** Scope results to one dataset (e.g. the search page's active dataset). */
  datasetIds?: string[];
  placeholder?: string;
  className?: string;
  /** Offer the typed text itself as a pick (e.g. "any mention of …" -- values with no entity). */
  onSelectText?: (text: string) => void;
  /** Already-picked entities to leave out of the list (multi-select callers). */
  excludeIds?: string[];
  /** Already-picked mention values -- the "Any mention of …" pick is hidden for these. */
  excludeTexts?: string[];
  /** Mirror the typed text to the caller (e.g. the graph highlights matching nodes). */
  onQueryChange?: (query: string) => void;
  disabled?: boolean;
  /** Text the search starts with when opened (e.g. the name being resolved). */
  initialQuery?: string;
  /** Listed first under "Suggested", whatever is typed. */
  pinned?: PinnedEntity[];
  /** Replaces the field-style trigger (e.g. a small action button). */
  trigger?: ReactNode;
  align?: "start" | "center" | "end";
  /** Show the search box and list in place (inside a filter's popover), not behind a field-style trigger. */
  inline?: boolean;
}

/** Type-ahead picker over the entity graph, backed by `GET /entities`. */
export function EntityPicker({
  value,
  valueName,
  onSelect,
  entityTypes = [],
  datasetIds,
  placeholder = "Search entities…",
  className,
  onSelectText,
  excludeIds = [],
  excludeTexts = [],
  onQueryChange,
  disabled = false,
  initialQuery = "",
  pinned = [],
  trigger,
  align,
  inline = false,
}: EntityPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQueryState] = useState(initialQuery);
  const setQuery = (next: string) => {
    setQueryState(next);
    onQueryChange?.(next);
  };
  const debouncedQuery = useDebounce(query, 250);

  const singleType = entityTypes.length === 1 ? entityTypes[0] : undefined;
  const { data, isFetching } = useEntityList(
    {
      query: debouncedQuery || undefined,
      entityType: singleType,
      datasetIds,
      // most-mentioned first, typing or not -- one-off spellings of a name sink to the bottom
      sortBy: "mentionCount",
      sortOrder: "desc",
      limit: 20,
      page: 1,
    },
    open || inline
  ); // closed pickers (three sit in the search filter bar) shouldn't load on page render

  const allow = new Set(entityTypes);
  const excluded = new Set([...excludeIds, ...pinned.map((p) => p.id)]);
  const entities = (data?.data ?? []).filter(
    (e) => (allow.size === 0 || allow.has(e.entityType)) && !excluded.has(e.id)
  );
  const shown = [...pinned, ...entities] as { isProvisional?: boolean; isVerified?: boolean }[];
  const trimmed = query.trim();
  const isTextPicked = excludeTexts.some((text) => text.toLowerCase() === trimmed.toLowerCase());
  const typedText = onSelectText && !isTextPicked ? trimmed : "";
  const pick = (id: string, displayName: string | undefined, entityType: EntityType) => {
    onSelect(id, displayName, entityType);
    setOpen(false);
    setQuery(initialQuery);
  };

  const list = (
    <Command shouldFilter={false} className={cn(inline && "bg-transparent", inline && className)}>
      <CommandInput
        placeholder={inline ? placeholder : "Search…"}
        value={query}
        onValueChange={setQuery}
        className="text-xs"
        autoFocus={inline}
      />
      <CommandList>
        {typedText && (
          <CommandGroup>
            <CommandItem
              value={`text:${typedText}`}
              onSelect={() => {
                onSelectText?.(typedText);
                setOpen(false);
                setQuery("");
              }}
              className="gap-2 text-xs"
            >
              <TextQuote size={12} className="shrink-0 text-muted-foreground" />
              <span className="flex-1 truncate">
                Any mention of <span className="font-medium text-foreground">“{typedText}”</span>
              </span>
            </CommandItem>
          </CommandGroup>
        )}
        {pinned.length > 0 && (
          <CommandGroup heading="Suggested">
            {pinned.map((p) => {
              const meta = ENTITY_TYPE_META[p.entityType];
              return (
                <CommandItem
                  key={p.id}
                  value={`pinned:${p.id}`}
                  onSelect={() => pick(p.id, p.displayName, p.entityType)}
                  className="gap-2 text-xs"
                >
                  <meta.Icon size={12} aria-label={meta.label} className={cn("shrink-0", meta.textClass)} />
                  <span className="flex-1 truncate">{p.displayName}</span>
                  {p.isProvisional && <AutoCreatedMark />}
                </CommandItem>
              );
            })}
          </CommandGroup>
        )}
        {!isFetching && entities.length === 0 && !typedText && !pinned.length && (
          <CommandEmpty className="py-4 text-xs text-muted-foreground">
            {isTextPicked ? "Already added" : query ? "No match" : "Type to search"}
          </CommandEmpty>
        )}
        <CommandGroup heading={pinned.length && entities.length ? "Entities" : undefined}>
          {entities.map((e) => {
            const meta = ENTITY_TYPE_META[e.entityType];
            return (
              <CommandItem
                key={e.id}
                value={e.id}
                onSelect={() => pick(e.id, entityLabel(e.displayName), e.entityType)}
                className="gap-2 text-xs"
              >
                <Check className={cn("h-3 w-3 shrink-0", value === e.id ? "opacity-100" : "opacity-0")} />
                <meta.Icon size={12} aria-label={meta.label} className={cn("shrink-0", meta.textClass)} />
                <span className="flex-1 truncate">{entityLabel(e.displayName)}</span>
                {e.isVerified && <VerifiedMark />}
                {e.isProvisional && <AutoCreatedMark />}
                <span className="text-[11px] tabular-nums text-muted-foreground" title="Mentions in the data">
                  {e.mentionCount.toLocaleString()}
                </span>
              </CommandItem>
            );
          })}
        </CommandGroup>
      </CommandList>
      {shown.some((e) => e.isProvisional || e.isVerified) && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-0.5 border-t border-border px-2 py-1.5 text-[11px] text-muted-foreground">
          {shown.some((e) => e.isProvisional) && (
            <span className="flex items-center gap-1">
              <Sparkles size={11} className="text-annotation" /> auto-created, not reviewed
            </span>
          )}
          {shown.some((e) => e.isVerified) && (
            <span className="flex items-center gap-1">
              <BadgeCheck size={11} className="text-primary" /> verified
            </span>
          )}
          <span>number = mentions</span>
        </p>
      )}
    </Command>
  );
  if (inline) return list;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {trigger ?? (
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            className={cn("h-10 w-full justify-between border-border bg-muted/40 text-xs hover:bg-muted/60", className)}
          >
            <span className={cn("truncate", value ? "text-foreground" : "text-muted-foreground")}>
              {valueName ?? value ?? placeholder}
            </span>
            <ChevronsUpDown className="ml-2 h-3 w-3 shrink-0 text-muted-foreground" />
          </Button>
        )}
      </PopoverTrigger>
      <PopoverContent className="w-72 border-border bg-popover p-0" align={align}>
        {list}
      </PopoverContent>
    </Popover>
  );
}

function AutoCreatedMark() {
  return (
    <span
      title="Auto-created: the resolver made this entity from names in the data; nobody has reviewed it yet"
      className="shrink-0"
    >
      <Sparkles size={11} aria-label="Auto-created, not reviewed" className="text-annotation" />
    </span>
  );
}

function VerifiedMark() {
  return (
    <span title="Verified: a reviewer confirmed this entity" className="shrink-0">
      <BadgeCheck size={12} aria-label="Verified" className="text-primary" />
    </span>
  );
}
