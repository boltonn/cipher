import type { MentionProvenance } from "@/features/entities/types";

/** Where a mention counts as "in text": written in the body, found by NER or a pattern. */
export const IN_TEXT_PROVENANCE: MentionProvenance[] = ["text", "pattern"];

/**
 * Search deep link: every file with a mention of `value` (a name group, an IP, ...), opened for review.
 * `inText` keeps only body-text hits (not email headers or ID-document / vCard fields), matching an "N in text" count.
 */
/** The one dataset a record is in, to scope a search link to it; none when it's in several. */
export function soleDatasetId(datasetIds: string[] | undefined): string | null {
  return datasetIds?.length === 1 ? datasetIds[0] : null;
}

export function mentionSearchHref(value: string, datasetId?: string | null, { inText = false } = {}) {
  const params = new URLSearchParams({ mentionValue: value });
  if (datasetId) params.set("datasetId", datasetId);
  if (inText) params.set("mentionWhere", "text");
  return `/search/text?${params}`;
}
