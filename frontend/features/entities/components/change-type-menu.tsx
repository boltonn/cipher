"use client";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useRetypeEntities } from "@/features/entities/hooks/use-entity-matches";
import { entityLabel } from "@/features/entities/lib/entity-label";
import type { Entity, EntityType } from "@/features/entities/types";
import { Shapes } from "lucide-react";
import { toast } from "sonner";

const RETYPE_TARGETS: EntityType[] = ["person", "organization", "product", "group", "location"];

type RetypeEntity = Pick<Entity, "id" | "displayName" | "entityType">;

function useChangeType(entities: RetypeEntity[], onDone?: (entityIds: string[]) => void) {
  const retype = useRetypeEntities();
  const change = (type: EntityType) => {
    const label = ENTITY_TYPE_META[type].label.toLowerCase();
    retype.mutate(
      { entityIds: entities.map((e) => e.id), entityType: type },
      {
        onSuccess: ({ retyped, placesMatched, mergesSuggested, entityIds }) => {
          const notes = [
            placesMatched > 0 && `${placesMatched} matched a known place and merged into it`,
            mergesSuggested > 0 &&
              `${mergesSuggested} possible duplicate${mergesSuggested === 1 ? "" : "s"} of the new type to review`,
          ].filter(Boolean);
          toast.success(
            retyped === 1
              ? `${entityLabel(entities[0].displayName)} is now ${label}`
              : `Changed ${retyped} to ${label}`,
            notes.length ? { description: notes.join(" · ") } : undefined
          );
          onDone?.(entityIds);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn’t change the type"),
      }
    );
  };
  return { change, isPending: retype.isPending };
}

function TypeItems({ entities, onPick }: { entities: RetypeEntity[]; onPick: (type: EntityType) => void }) {
  const current = new Set(entities.map((e) => e.entityType));
  return RETYPE_TARGETS.filter((type) => !(current.size === 1 && current.has(type))).map((type) => {
    const { Icon, label, textClass } = ENTITY_TYPE_META[type];
    return (
      <DropdownMenuItem key={type} className="gap-2 text-xs" onSelect={() => onPick(type)}>
        <Icon size={12} className={textClass} /> {label}
      </DropdownMenuItem>
    );
  });
}

interface ChangeTypeProps {
  entities: RetypeEntity[];
  /** Called with the entities' ids after the change: one that became a known place has that place's id. */
  onDone?: (entityIds: string[]) => void;
}

/** Retype auto-created entities -- e.g. `Maplecrest Towers` minted as a person, `DELAWARE` as an organization. */
export function ChangeTypeMenu({ entities, onDone, children }: ChangeTypeProps & { children: React.ReactNode }) {
  const { change, isPending } = useChangeType(entities, onDone);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={isPending}>
        {children}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="text-xs">
        <DropdownMenuLabel className="text-[11px] text-muted-foreground">Change type to</DropdownMenuLabel>
        <TypeItems entities={entities} onPick={change} />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** "Change type" in an entity page's header; nothing for a verified entity, whose type is settled. */
export function ChangeTypeButton({ entity, onDone }: { entity: Entity; onDone: (entityId: string) => void }) {
  if (!entity.isProvisional || !RETYPE_TARGETS.includes(entity.entityType)) return null;
  return (
    <ChangeTypeMenu entities={[entity]} onDone={([entityId]) => onDone(entityId)}>
      <Button variant="outline" className="h-9 gap-2 text-xs">
        <Shapes size={14} />
        Change type
      </Button>
    </ChangeTypeMenu>
  );
}
