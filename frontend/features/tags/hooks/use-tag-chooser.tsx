"use client";

import { useState } from "react";
import { CreateTagDialog } from "../components/create-tag-dialog";
import { TagIcon } from "../tag-icons";
import { tagName } from "../tag-name";
import type { TagDefinition, TagTargetType } from "../types";
import { useTagDefinitions } from "./use-tag-definitions";

/**
 * Turn typed text into a tag from the shared vocabulary: an existing tag is used as is, a new name opens
 * the New tag dialog (description, icon, similar tags) and continues once it is created or swapped.
 * Render `dialog` once next to the input.
 */
export function useTagChooser(targetType: TagTargetType) {
  const { data: definitions = [] } = useTagDefinitions(targetType);
  const [pending, setPending] = useState<{ text: string; then: (name: string) => void } | null>(null);
  const find = (text: string) => definitions.find((tag) => tagName(tag.name) === tagName(text));

  const choose = (text: string, then: (name: string) => void) => {
    const existing = find(text);
    if (existing) then(existing.name);
    else if (tagName(text)) setPending({ text: text.trim(), then });
  };

  const dialog = (
    <CreateTagDialog
      name={pending?.text ?? null}
      targetType={targetType}
      definitions={definitions}
      onOpenChange={(open) => !open && setPending(null)}
      onChosen={(name) => {
        pending?.then(name);
        setPending(null);
      }}
    />
  );
  return { definitions, find, choose, dialog };
}

/** A tag in a suggestion list: its icon, name and (when described) what it means. */
export function TagOption({ tag }: { tag: Pick<TagDefinition, "name" | "icon" | "description"> }) {
  return (
    <span className="flex min-w-0 items-start gap-2">
      <TagIcon icon={tag.icon} className="mt-0.5 size-3.5 text-muted-foreground" />
      <span className="min-w-0">
        <span className="block truncate">{tag.name}</span>
        {tag.description && <span className="block truncate text-[11px] text-muted-foreground">{tag.description}</span>}
      </span>
    </span>
  );
}
