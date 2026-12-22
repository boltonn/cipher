"use client";

import { Checkbox } from "@/components/ui/checkbox";
import { EmblemImage } from "@/features/emblems/components/emblem-image";
import type { Emblem } from "@/features/emblems/types";
import { cn } from "@/lib/utils";
import { FileSearch } from "lucide-react";

/**
 * A look-alike group's images to pick from: click an image to tick or untick it, the corner button opens the
 * file it was found in. Actions on the group apply to the ticked images; "Separate" splits them off.
 */
export function EmblemGroupGrid({
  emblems,
  selectedIds,
  onSelectedIdsChange,
  onOpen,
}: {
  emblems: Emblem[];
  selectedIds: Set<string>;
  onSelectedIdsChange: (ids: Set<string>) => void;
  onOpen: (emblem: Emblem) => void;
}) {
  const toggle = (id: string) => {
    const next = new Set(selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onSelectedIdsChange(next);
  };
  const isAll = selectedIds.size === emblems.length;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        <span className="tabular-nums">
          {selectedIds.size} of {emblems.length} ticked
        </span>
        <button
          type="button"
          onClick={() => onSelectedIdsChange(isAll ? new Set() : new Set(emblems.map((emblem) => emblem.id)))}
          className="text-primary hover:underline"
        >
          {isAll ? "Untick all" : "Tick all"}
        </button>
      </div>
      <div className="grid grid-cols-3 gap-2">
        {emblems.map((emblem) => {
          const isSelected = selectedIds.has(emblem.id);
          return (
            <div
              key={emblem.id}
              className={cn(
                "group relative rounded-lg border border-border bg-background",
                isSelected ? "border-primary ring-2 ring-primary/40" : "opacity-60 hover:opacity-100"
              )}
            >
              <button
                type="button"
                onClick={() => toggle(emblem.id)}
                aria-pressed={isSelected}
                aria-label={isSelected ? "Untick this image" : "Tick this image"}
                className="block w-full"
              >
                <EmblemImage emblem={emblem} className="h-24 w-full rounded-lg" />
              </button>
              <Checkbox
                checked={isSelected}
                onCheckedChange={() => toggle(emblem.id)}
                aria-hidden
                tabIndex={-1}
                className="pointer-events-none absolute top-1.5 left-1.5 bg-background"
              />
              <button
                type="button"
                onClick={() => onOpen(emblem)}
                title="Open the file it was found in"
                className="absolute top-1 right-1 rounded-md bg-background/90 p-1 text-muted-foreground opacity-0 shadow-sm group-hover:opacity-100 hover:text-foreground focus-visible:opacity-100"
              >
                <FileSearch size={13} />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
