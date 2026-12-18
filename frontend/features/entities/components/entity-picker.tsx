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
    open
  ); // closed pickers (three sit in the search filter bar) shouldn't load on page render

  const allow = new Set(entityTypes);
  const excluded = new Set([...excludeIds, ...pinned.map((p) => p.id)]);
  const entities = (data?.data ?? []).filter(
    (e) => (allow.size === 0 || allow.has(e.entityType)) && !excluded.has(e.id)
  );
  const trimmed = query.trim();
  const isTextPicked = excludeTexts.some((text) => text.toLowerCase() === trimmed.toLowerCase());
  const typedText = onSelectText && !isTextPicked ? trimmed : "";
  const pick = (id: string, displayName: string | undefined, entityType: EntityType) => {
    onSelect(id, displayName, entityType);
    setOpen(false);
    setQuery(initialQuery);
  };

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
        <Command shouldFilter={false}>
          <CommandInput placeholder="Search…" value={query} onValueChange={setQuery} className="text-xs" />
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
                      {p.isProvisional && (
                        <Sparkles size={11} aria-label="Auto-created" className="shrink-0 text-annotation" />
                      )}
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
                    {e.isVerified && <BadgeCheck size={12} aria-label="Verified" className="shrink-0 text-primary" />}
                    {e.isProvisional && (
                      <Sparkles size={11} aria-label="Auto-created" className="shrink-0 text-annotation" />
                    )}
                    <span className="text-[11px] tabular-nums text-muted-foreground" title="Mentions">
                      {e.mentionCount.toLocaleString()}
                    </span>
                  </CommandItem>
                );
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
