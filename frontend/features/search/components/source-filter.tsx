"use client";

import { Command, CommandGroup, CommandItem, CommandList } from "@/components/ui/command";
import { FilterPill } from "@/components/filter-group";
import { cn } from "@/lib/utils";
import { Ban, Check, Database } from "lucide-react";
import { useSourceFacets } from "../hooks/use-source-facets";
import type { SearchFilters, SourceValueCount } from "../types";

type SourceFilterState = "include" | "exclude";

type SourceKind = "messageStates" | "sourceTags";

const EXCLUDE_KEY = { messageStates: "excludeMessageStates", sourceTags: "excludeSourceTags" } as const;

const SOURCE_KINDS: { kind: SourceKind; heading: string }[] = [
  { kind: "messageStates", heading: "Message state" },
  { kind: "sourceTags", heading: "Source tags" },
];

/** How these values got here -- the "how" half of "from the data", shown wherever they are. */
export const SOURCE_ORIGIN =
  "From the data, as exported -- the mail client's own labels (Gmail X-Gmail-Labels, Outlook X-Folder). Not a cipher user's or a model's call.";

const JUNK: { kind: SourceKind; value: string }[] = [
  { kind: "messageStates", value: "spam" },
  { kind: "sourceTags", value: "promotions" },
];

export const sourceLabel = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);

function stateOf(filters: SearchFilters, kind: SourceKind, value: string): SourceFilterState | undefined {
  if (filters[kind]?.includes(value)) return "include";
  if (filters[EXCLUDE_KEY[kind]]?.includes(value)) return "exclude";
  return undefined;
}

function withState(
  filters: SearchFilters,
  kind: SourceKind,
  value: string,
  state: SourceFilterState | undefined
): SearchFilters {
  const excludeKey = EXCLUDE_KEY[kind];
  const included = (filters[kind] ?? []).filter((other) => other !== value);
  const excluded = (filters[excludeKey] ?? []).filter((other) => other !== value);
  if (state === "include") included.push(value);
  if (state === "exclude") excluded.push(value);
  return {
    ...filters,
    [kind]: included.length ? included : undefined,
    [excludeKey]: excluded.length ? excluded : undefined,
  };
}

const NEXT_STATE = { off: "include", include: "exclude", exclude: undefined } as const;

interface SourceFilterProps {
  datasetIds: string[];
  filters: SearchFilters;
  onFiltersChange: (filters: SearchFilters) => void;
  defaultOpen?: boolean;
}

/** "From the data: spam, not promotions" -- what the data itself says (spam folder, Gmail's tabs); each click cycles only -> hide -> off. */
export function SourceFilter({ datasetIds, filters, onFiltersChange, defaultOpen }: SourceFilterProps) {
  const { data: facets } = useSourceFacets(datasetIds);
  const cycle = (kind: SourceKind, value: string) =>
    onFiltersChange(withState(filters, kind, value, NEXT_STATE[stateOf(filters, kind, value) ?? "off"]));
  const active = SOURCE_KINDS.flatMap(({ kind }) => [
    ...(filters[kind] ?? []).map((value) => ({ kind, value, state: "include" as const })),
    ...(filters[EXCLUDE_KEY[kind]] ?? []).map((value) => ({ kind, value, state: "exclude" as const })),
  ]);
  const available = (kind: SourceKind): SourceValueCount[] => facets?.[kind] ?? [];
  const junk = JUNK.filter(({ kind, value }) => available(kind).some((facet) => facet.value === value));
  const hideJunk = () =>
    onFiltersChange(junk.reduce((next, { kind, value }) => withState(next, kind, value, "exclude"), filters));

  const clearAll = () =>
    onFiltersChange(active.reduce((next, { kind, value }) => withState(next, kind, value, undefined), filters));
  const summary = active.length
    ? active.map(({ value, state }) => (state === "exclude" ? `not ${value}` : sourceLabel(value))).join(", ")
    : undefined;

  return (
    <FilterPill
      label="From the data"
      icon={Database}
      title={SOURCE_ORIGIN}
      summary={summary}
      onClear={clearAll}
      defaultOpen={defaultOpen}
      contentClassName="w-72"
    >
      <p className="border-b border-border px-3 py-2 text-[11px] text-muted-foreground">
        {SOURCE_ORIGIN} Click to cycle: only → hide → off.
      </p>
      <Command>
        <CommandList>
          {junk.length > 0 && (
            <CommandGroup>
              <CommandItem onSelect={hideJunk} className="gap-2 text-xs">
                <Ban className="h-3 w-3 shrink-0" />
                Hide {junk.map(({ value }) => value).join(" & ")}
              </CommandItem>
            </CommandGroup>
          )}
          {SOURCE_KINDS.map(({ kind, heading }) =>
            available(kind).length ? (
              <CommandGroup key={kind} heading={heading}>
                {available(kind).map(({ value, fileCount }) => {
                  const state = stateOf(filters, kind, value);
                  const Icon = state === "exclude" ? Ban : Check;
                  return (
                    <CommandItem
                      key={value}
                      value={`${kind}:${value}`}
                      onSelect={() => cycle(kind, value)}
                      className="gap-2 text-xs"
                    >
                      <span
                        className={cn(
                          "flex size-4 shrink-0 items-center justify-center rounded border",
                          state
                            ? "border-foreground/30 bg-secondary text-secondary-foreground"
                            : "border-border text-transparent"
                        )}
                      >
                        <Icon className="size-3" />
                      </span>
                      <span className="flex-1 truncate">{sourceLabel(value)}</span>
                      <span className="text-[11px] tabular-nums text-muted-foreground">
                        {fileCount.toLocaleString()}
                      </span>
                    </CommandItem>
                  );
                })}
              </CommandGroup>
            ) : null
          )}
        </CommandList>
      </Command>
    </FilterPill>
  );
}
