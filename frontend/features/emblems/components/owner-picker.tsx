"use client";

import { EntityPicker, type PinnedEntity } from "@/features/entities/components/entity-picker";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import type { EntityType } from "@/features/entities/types";
import { ownerLabel } from "@/features/emblems/components/emblem-assigned";
import { InFilterPopover } from "@/components/filter-group";
import { use, useState } from "react";

/** An owner offered before any search (proposed for the same mark, in the proposed owner's chart). */
export interface PossibleOwner {
  id: string;
  displayName: string | null;
  entityType: string;
  reason: string;
}

/** Names closest to the emblem's read text, pinned under the possible owners. */
const CLOSEST_LIMIT = 5;

/**
 * Dropdown over the entities an emblem can belong to (organizations and groups), with their emblems: the
 * likeliest owners pinned first (`possible`, then the names closest to `initialQuery`), then a free-text search.
 */
export function OwnerPicker({
  datasetIds,
  onSelect,
  placeholder = "Assign to…",
  initialQuery = "",
  possible = [],
  excludeIds = [],
  disabled = false,
  className,
}: {
  datasetIds: string[];
  onSelect: (entityId: string, displayName: string) => void;
  placeholder?: string;
  /** The name read in the emblem: organizations named most like it are pinned (the search box stays empty). */
  initialQuery?: string;
  /** Pinned first, under "Suggested". */
  possible?: PossibleOwner[];
  /** Left out everywhere (e.g. the owner already proposed, under "Different owner"). */
  excludeIds?: string[];
  disabled?: boolean;
  className?: string;
}) {
  const [isOpenState, setOpen] = useState(false);
  const isInline = use(InFilterPopover);
  const isOpen = isOpenState || isInline;
  const [isTyping, setTyping] = useState(false);
  const readName = initialQuery.trim();
  const closest = useEntityList(
    {
      query: readName || undefined,
      entityType: "organization",
      datasetIds: datasetIds.length ? datasetIds : undefined,
      sortBy: "relevance",
      sortOrder: "desc",
      limit: CLOSEST_LIMIT,
      page: 1,
    },
    isOpen && !!readName
  );
  const pinned: PinnedEntity[] = [
    ...possible.map((owner) => ({
      id: owner.id,
      displayName: ownerLabel(owner.displayName),
      entityType: owner.entityType as EntityType,
    })),
    // names like the read text help until a search is typed; then the typed results lead
    ...(isTyping ? [] : (closest.data?.data ?? [])).map((owner) => ({
      id: owner.id,
      displayName: ownerLabel(owner.displayName),
      entityType: owner.entityType,
      isProvisional: owner.isProvisional,
    })),
  ].filter(
    (owner, index, all) => !excludeIds.includes(owner.id) && all.findIndex((other) => other.id === owner.id) === index
  );

  return (
    <EntityPicker
      entityTypes={["organization", "group"]}
      datasetIds={datasetIds.length ? datasetIds : undefined}
      pinned={pinned}
      excludeIds={excludeIds}
      placeholder={placeholder}
      disabled={disabled}
      onOpenChange={setOpen}
      onQueryChange={(query) => setTyping(!!query.trim())}
      onSelect={(entityId, displayName) => onSelect(entityId, ownerLabel(displayName))}
      align="end"
      className={isInline ? className : className ? `h-8 ${className}` : "h-8"}
    />
  );
}
