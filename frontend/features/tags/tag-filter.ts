import type { TagFilterState, TagFilterValue } from "./types";

/** The score a model's prediction must reach to count as a predicted tag (the backend's `min_tag_score`). */
export const DEFAULT_MIN_TAG_SCORE = 0.5;

const FIELDS: Record<TagFilterState, "tags" | "negativeTags"> = {
  positive: "tags",
  negative: "negativeTags",
};

/** Every filtered tag with its state, positive first. */
export function tagFilterEntries(value: TagFilterValue): { tag: string; state: TagFilterState }[] {
  return (Object.keys(FIELDS) as TagFilterState[]).flatMap((state) =>
    (value[FIELDS[state]] ?? []).map((tag) => ({ tag, state }))
  );
}

export function tagFilterState(value: TagFilterValue, tag: string): TagFilterState | undefined {
  return tagFilterEntries(value).find((entry) => entry.tag === tag)?.state;
}

/** Put `tag` in `state`'s list (and out of the other); `undefined` drops it. Empty lists become undefined. */
export function withTagFilterState(
  value: TagFilterValue,
  tag: string,
  state: TagFilterState | undefined
): TagFilterValue {
  const next: TagFilterValue = { ...value };
  for (const [fieldState, field] of Object.entries(FIELDS) as [TagFilterState, "tags" | "negativeTags"][]) {
    const tags = (value[field] ?? []).filter((t) => t !== tag);
    if (fieldState === state) tags.push(tag);
    next[field] = tags.length ? tags : undefined;
  }
  return next;
}

/** Clicking a state's button turns it on, or off when it is already on. */
export function toggledTagFilterState(
  current: TagFilterState | undefined,
  clicked: TagFilterState
): TagFilterState | undefined {
  return current === clicked ? undefined : clicked;
}

/** No tag filters, and back to verified or not. */
export function withoutTagFilters(value: TagFilterValue): TagFilterValue {
  return { ...value, tags: undefined, negativeTags: undefined, isVerified: undefined };
}

export function hasTagFilters(value: TagFilterValue): boolean {
  return tagFilterEntries(value).length > 0;
}
