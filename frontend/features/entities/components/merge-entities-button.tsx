"use client";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { useMergeEntities } from "@/features/entities/hooks/use-entity-matches";
import { entityLabel } from "@/features/entities/lib/entity-label";
import type { Entity } from "@/features/entities/types";
import { GitMerge } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

type Mergeable = Pick<Entity, "id" | "displayName" | "entityType"> & { mentionCount?: number };

/**
 * Merge picked entities of one type: keep one of them (the others fold into it -- mentions, edges and faces
 * move, their names become aliases) or fold them all into another entity found by name.
 */
export function MergeEntitiesButton({
  entities,
  datasetIds,
  disabled,
  onDone,
}: {
  entities: Mergeable[];
  datasetIds: string[];
  disabled?: boolean;
  onDone: () => void;
}) {
  const merge = useMergeEntities(onDone);
  const [open, setOpen] = useState(false);
  const types = new Set(entities.map((e) => e.entityType));
  const mergeType = types.size === 1 ? entities[0].entityType : undefined;
  const canMerge = !!mergeType && mergeType !== "selector" && mergeType !== "event";
  const mergeInto = (targetId: string, targetName: string) => {
    setOpen(false);
    merge.mutate(
      { targetId, sourceIds: entities.map((e) => e.id).filter((id) => id !== targetId) },
      { onSuccess: () => toast.success(`Merged into ${targetName}`) }
    );
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          disabled={disabled || merge.isPending || !canMerge}
          className="h-7 gap-1 text-[11px]"
          title={canMerge ? "Fold the picked entities into one" : "Pick entities of one type to merge"}
        >
          <GitMerge size={12} /> Merge {entities.length}…
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 space-y-2 border-border bg-popover p-3 text-xs" align="end">
        <p className="text-[11px] text-muted-foreground">
          Keep which one? The others fold into it — their mentions move over and their names become aliases.
        </p>
        <ul className="max-h-48 space-y-1 overflow-y-auto">
          {entities
            .toSorted((a, b) => (b.mentionCount ?? 0) - (a.mentionCount ?? 0))
            .map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-muted"
                  onClick={() => mergeInto(e.id, entityLabel(e.displayName))}
                >
                  <span className="flex-1 truncate font-medium">{entityLabel(e.displayName)}</span>
                  {e.mentionCount != null && (
                    <span className="shrink-0 text-[11px] text-muted-foreground">
                      {e.mentionCount.toLocaleString()} mentions
                    </span>
                  )}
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
              excludeIds={entities.map((e) => e.id)}
              className="rounded-md border border-border [&_[cmdk-list]]:max-h-48"
              inline
            />
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
