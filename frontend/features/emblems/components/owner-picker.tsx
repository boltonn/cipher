"use client";

import { Autocomplete, AutocompleteContent, AutocompleteInput, AutocompleteItem } from "@/components/ui/autocomplete";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import { ownerLabel } from "@/features/emblems/components/emblem-assigned";
import type { EntityListItem, EntityType } from "@/features/entities/types";
import { useDebounce } from "@/hooks/use-debounce";
import { cn } from "@/lib/utils";
import { useState } from "react";

type OwnerType = Extract<EntityType, "organization" | "group">;

/** Type-ahead over the entities an emblem can belong to: organizations and (club) groups, most-mentioned first. */
export function OwnerPicker({
  datasetIds,
  onSelect,
  placeholder = "Assign to…",
  initialQuery = "",
  disabled = false,
  className,
}: {
  datasetIds: string[];
  /** Search to start from, e.g. the name read in the emblem (remount with a `key` to change it). */
  initialQuery?: string;
  onSelect: (entityId: string, displayName: string) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}) {
  const [query, setQuery] = useState(initialQuery);
  const [isOpen, setOpen] = useState(false);
  const debouncedQuery = useDebounce(query.trim(), 250);
  const params = (entityType: OwnerType) => ({
    query: debouncedQuery || undefined,
    entityType,
    datasetIds: datasetIds.length ? datasetIds : undefined,
    sortBy: "mentionCount" as const,
    sortOrder: "desc" as const,
    limit: 10,
    page: 1,
  });
  const lists = [useEntityList(params("organization"), isOpen), useEntityList(params("group"), isOpen)];
  const owners: EntityListItem[] = lists
    .flatMap((list) => list.data?.data ?? [])
    .sort((a, b) => b.mentionCount - a.mentionCount);

  return (
    <Autocomplete className={className} onOpenChange={setOpen} disabled={disabled}>
      <AutocompleteInput value={query} onValueChange={setQuery} placeholder={placeholder} className="h-8 text-xs" />
      <AutocompleteContent
        isLoading={lists.some((list) => list.isFetching)}
        emptyMessage={debouncedQuery ? "No organization or group by that name" : "Type to search"}
      >
        {owners.map((owner) => {
          const meta = ENTITY_TYPE_META[owner.entityType];
          return (
            <AutocompleteItem
              key={owner.id}
              value={owner.id}
              onSelect={() => {
                onSelect(owner.id, ownerLabel(owner.displayName));
                setQuery("");
              }}
              className="gap-2 text-xs"
            >
              <meta.Icon size={12} aria-label={meta.label} className={cn("shrink-0", meta.textClass)} />
              <span className="flex-1 truncate">{ownerLabel(owner.displayName)}</span>
              <span className="text-[11px] tabular-nums text-muted-foreground" title="Mentions in the data">
                {owner.mentionCount.toLocaleString()}
              </span>
            </AutocompleteItem>
          );
        })}
      </AutocompleteContent>
    </Autocomplete>
  );
}
