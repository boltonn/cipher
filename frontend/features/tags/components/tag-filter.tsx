"use client";

import { TagsInput } from "@/components/tags-input";
import { useTagDefinitions } from "@/features/tags/hooks/use-tag-definitions";
import type { TagTargetType } from "@/features/tags/types";

/** A tag filter: pick tags from the vocabulary (with what each means); a match on any one counts. */
export function TagFilter({
  targetType,
  value,
  onChange,
  className,
}: {
  targetType: TagTargetType;
  value: string[];
  onChange: (tags: string[]) => void;
  className?: string;
}) {
  const { data: definitions = [], isPending } = useTagDefinitions(targetType);
  return (
    <TagsInput
      value={value}
      onChange={onChange}
      placeholder={value.length ? "" : "Any tag"}
      suggestions={definitions.map((definition) => definition.name)}
      describeSuggestion={(tag) => definitions.find((definition) => definition.name === tag)?.description ?? undefined}
      isLoadingSuggestions={isPending}
      className={className}
    />
  );
}
