"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useDataset, useDatasets } from "@/features/datasets/api";
import { DatasetLock } from "@/features/datasets/components/dataset-lock";
import { InfoHint } from "@/features/graph/components/graph-controls";
import { useDebounce } from "@/hooks/use-debounce";
import { cn } from "@/lib/utils";
import { Check, ChevronsUpDown, Database, Lock, X } from "lucide-react";
import { useState } from "react";

interface DatasetMultiSelectComboboxProps {
  value: string[];
  onChange: (datasetIds: string[]) => void;
  placeholder?: string;
  className?: string;
  /** Trigger only, no chips of the selection below it (for tight toolbars). */
  compact?: boolean;
  triggerClassName?: string;
  /** Search only: also check every discoverable dataset the user isn't a member of for matches (names only). */
  discoverableCheck?: DiscoverableCheck;
}

export interface DiscoverableCheck {
  isOn: boolean;
  onChange: (isOn: boolean) => void;
  /** Discoverable datasets the last search matched, marked in the list. */
  matchedIds?: string[];
}

const ALL_MINE_HINT =
  "Search every dataset you're a member of, plus open reference decks. Pick datasets below to narrow it.";
const DISCOVERABLE_HINT =
  "Discoverable datasets (with a lock) are listed to you, but you aren't a member. With this on, keyword " +
  "searches, face and photo searches and entity name searches also check them and tell you which ones match, " +
  "by name only: you never see their results. Ask an admin to add you to one.";

/** Multi-select dataset filter: type-ahead search backed by the real /datasets endpoint. */
export function DatasetMultiSelectCombobox({
  value,
  onChange,
  placeholder = "Filter by dataset...",
  className,
  compact = false,
  triggerClassName,
  discoverableCheck,
}: DatasetMultiSelectComboboxProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const debouncedQuery = useDebounce(query, 250);

  const { data, isFetching } = useDatasets({ query: debouncedQuery || undefined, limit: 20 });
  const datasets = data?.pages.flatMap((page) => page.data) ?? [];

  const toggle = (datasetId: string) => {
    const next = new Set(value);
    if (next.has(datasetId)) next.delete(datasetId);
    else next.add(datasetId);
    onChange(Array.from(next));
  };

  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={open}
            className={cn(
              "w-full justify-between bg-muted/40 border-border hover:bg-muted/60 text-xs h-9",
              triggerClassName
            )}
          >
            <span
              className={cn(
                "flex min-w-0 items-center gap-2",
                value.length > 0 ? "text-foreground" : "text-muted-foreground"
              )}
            >
              <Database size={14} className="text-muted-foreground shrink-0" />
              {value.length > 0 ? <SelectionLabel datasetIds={value} /> : placeholder}
              {discoverableCheck?.isOn && (
                <span className="flex shrink-0 items-center gap-0.5 text-muted-foreground">
                  + <Lock size={11} aria-label="and all discoverable datasets" />
                </span>
              )}
            </span>
            <ChevronsUpDown className="ml-2 h-3 w-3 shrink-0 text-muted-foreground" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-72 p-0 bg-popover border-border">
          <Command shouldFilter={false}>
            <CommandInput placeholder="Search datasets..." value={query} onValueChange={setQuery} className="text-xs" />
            <CommandList>
              {!isFetching && datasets.length === 0 && (
                <CommandEmpty className="text-xs text-muted-foreground py-4">No datasets found</CommandEmpty>
              )}
              {!query && (
                <>
                  <CommandGroup>
                    <CommandItem value="__all_mine__" onSelect={() => onChange([])} className="text-xs gap-2">
                      <Check className={cn("h-3 w-3 shrink-0", value.length === 0 ? "opacity-100" : "opacity-0")} />
                      <span className="flex-1">All of my datasets</span>
                      <InfoHint text={ALL_MINE_HINT} />
                    </CommandItem>
                    {discoverableCheck && (
                      <CommandItem
                        value="__all_discoverable__"
                        onSelect={() => discoverableCheck.onChange(!discoverableCheck.isOn)}
                        className="text-xs gap-2"
                      >
                        <Check
                          className={cn("h-3 w-3 shrink-0", discoverableCheck.isOn ? "opacity-100" : "opacity-0")}
                        />
                        <span className="flex-1">All discoverable datasets</span>
                        <InfoHint text={DISCOVERABLE_HINT} />
                      </CommandItem>
                    )}
                  </CommandGroup>
                  <CommandSeparator />
                </>
              )}
              <CommandGroup>
                {datasets.map((dataset) => (
                  <CommandItem
                    key={dataset.id}
                    value={dataset.id}
                    onSelect={() => toggle(dataset.id)}
                    disabled={!dataset.hasAccess}
                    className="text-xs gap-2"
                  >
                    <Check
                      className={cn("h-3 w-3 shrink-0", value.includes(dataset.id) ? "opacity-100" : "opacity-0")}
                    />
                    <span className="truncate flex-1">{dataset.name}</span>
                    {!dataset.hasAccess &&
                      discoverableCheck?.isOn &&
                      discoverableCheck.matchedIds?.includes(dataset.id) && (
                        <span className="shrink-0 text-[11px] font-medium text-foreground">matches</span>
                      )}
                    {!dataset.hasAccess && <DatasetLock />}
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>

      {!compact && value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((datasetId) => (
            <SelectedDatasetChip key={datasetId} datasetId={datasetId} onRemove={() => toggle(datasetId)} />
          ))}
        </div>
      )}
    </div>
  );
}

/** "rag", or "rag +2" -- the first selected dataset's name and how many more. */
function SelectionLabel({ datasetIds }: { datasetIds: string[] }) {
  const { data: first } = useDataset(datasetIds[0]);
  return (
    <>
      <span className="truncate">{first?.name ?? "…"}</span>
      {datasetIds.length > 1 && <span className="shrink-0 text-muted-foreground">+{datasetIds.length - 1}</span>}
    </>
  );
}

function SelectedDatasetChip({ datasetId, onRemove }: { datasetId: string; onRemove: () => void }) {
  const { data: dataset } = useDataset(datasetId);

  return (
    <Badge className="h-6 bg-primary/10 text-primary border-none text-[11px] font-medium gap-1 pr-1.5">
      {dataset?.name || "Unnamed"}
      <button
        type="button"
        onClick={onRemove}
        className="hover:text-foreground ml-0.5"
        aria-label={`Remove ${dataset?.name || "dataset"}`}
      >
        <X size={11} />
      </button>
    </Badge>
  );
}
