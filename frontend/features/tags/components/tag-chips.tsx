"use client";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { useTagDefinitions } from "../hooks/use-tag-definitions";
import { TagIcon, tagIconLookup } from "../tag-icons";
import type { TagTargetType } from "../types";

const SIZES = {
  sm: { chip: "h-5 gap-1 px-1.5 text-[11px]", icon: "size-3", more: "text-[11px]" },
  md: { chip: "h-7 gap-1.5 px-2.5 text-xs", icon: "size-3.5", more: "text-xs" },
} as const;

interface TagChipProps {
  tag: string;
  icon?: string | null;
  size?: keyof typeof SIZES;
  className?: string;
}

/** One tag: its icon and its name (underscores shown as spaces); the stored name on hover. */
export function TagChip({ tag, icon, size = "sm", className }: TagChipProps) {
  const s = SIZES[size];
  return (
    <Badge
      title={tag}
      className={cn("max-w-full border-none bg-primary/10 py-0 font-medium text-primary", s.chip, className)}
    >
      <TagIcon icon={icon} className={s.icon} />
      <span className="truncate">{tag.replaceAll("_", " ")}</span>
    </Badge>
  );
}

interface TagChipsProps {
  tags: string[];
  targetType: TagTargetType;
  /** Show this many, then "+N"; omit to show all. */
  max?: number;
  size?: keyof typeof SIZES;
  /** Pass false to keep the row on one line (cards and table cells). */
  wrap?: boolean;
  className?: string;
}

/** A row of tag chips with icons from the shared tag vocabulary; nothing when there are no tags. */
export function TagChips({ tags, targetType, max, size = "sm", wrap = true, className }: TagChipsProps) {
  const { data: definitions = [] } = useTagDefinitions(targetType);
  if (!tags.length) return null;
  const iconOf = tagIconLookup(definitions);
  const shown = max === undefined ? tags : tags.slice(0, max);
  const hidden = tags.slice(shown.length);
  return (
    <div className={cn("flex min-w-0 items-center gap-1", wrap ? "flex-wrap" : "overflow-hidden", className)}>
      {shown.map((tag) => (
        <TagChip key={tag} tag={tag} icon={iconOf(tag)} size={size} className={wrap ? undefined : "min-w-0"} />
      ))}
      {hidden.length > 0 && (
        <span
          title={hidden.join(", ")}
          className={cn("shrink-0 font-semibold text-muted-foreground", SIZES[size].more)}
        >
          +{hidden.length}
        </span>
      )}
    </div>
  );
}
