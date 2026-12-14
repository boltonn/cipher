"use client";

import { Switch } from "@/components/ui/switch";
import { SOURCE_ORIGIN } from "@/features/search/components/source-filter";
import { useSourceFacets } from "@/features/search/hooks/use-source-facets";

/**
 * The mail client's non-personal inbox categories (Gmail tabs). Always sent whole (matches the backend's
 * `HIDEABLE_SOURCE_TAGS`), so the Resolve queue reads its precounted figures.
 */
export const HIDEABLE_SOURCE_TAGS = ["promotions", "updates", "social", "forums"];

/**
 * "Include promotional mail" (off by default): review items whose only evidence is mail the client itself filed
 * under promotions, updates, social or forums drop out. Extraction still covers everything. Renders nothing when
 * the datasets carry none of those labels.
 */
export function SourceTagsToggle({
  datasetIds,
  value,
  onChange,
}: {
  datasetIds: string[];
  value: string[] | undefined;
  onChange: (excludeSourceTags: string[] | undefined) => void;
}) {
  const { data: facets } = useSourceFacets(datasetIds);
  const present = HIDEABLE_SOURCE_TAGS.filter((tag) => facets?.sourceTags?.some((facet) => facet.value === tag));
  if (!present.length) return null;

  return (
    <label
      className="flex items-center gap-2 text-xs font-medium text-muted-foreground"
      title={`Names seen only in mail the email client itself filed under ${present.join(", ")}. ${SOURCE_ORIGIN}`}
    >
      <Switch
        size="sm"
        checked={!value?.length}
        onCheckedChange={(checked) => onChange(checked ? undefined : HIDEABLE_SOURCE_TAGS)}
      />
      Include promotional mail
    </label>
  );
}
