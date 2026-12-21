"use client";

import type { MentionSource } from "@/features/entities/types";
import { FilterChoice, type FilterOption, FilterPill } from "@/components/filter-group";
import { DropdownMenuCheckboxItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu";
import { SOURCE_ORIGIN } from "@/features/search/components/source-filter";
import { useSourceFacets } from "@/features/search/hooks/use-source-facets";
import { Calendar, Contact, FileText, IdCard, Layers, Mail, Megaphone, Signature, Table2, UserPen } from "lucide-react";

/**
 * The mail client's non-personal inbox categories (Gmail tabs). Always sent whole (matches the backend's
 * `HIDEABLE_SOURCE_TAGS`), so the review lists read their precounted figures.
 */
export const HIDEABLE_SOURCE_TAGS = ["promotions", "updates", "social", "forums"];

/** A group of mention sources the review lists filter by: the kind of evidence that found the name. */
export type MentionSourceGroup =
  | "any"
  | "text"
  | "emailHeader"
  | "emailSignature"
  | "identityDocument"
  | "contact"
  | "table"
  | "calendar"
  | "analyst";

const SOURCE_GROUPS: (FilterOption<MentionSourceGroup> & { sources?: MentionSource[] })[] = [
  { value: "any", label: "Any", Icon: Layers },
  { value: "text", label: "Text", Icon: FileText, sources: ["nerd", "gliner", "llm", "membership"] },
  { value: "emailHeader", label: "Email headers", Icon: Mail, sources: ["emailHeaders"] },
  { value: "emailSignature", label: "Email signatures", Icon: Signature, sources: ["signature"] },
  { value: "identityDocument", label: "Identity documents", Icon: IdCard, sources: ["iddoc"] },
  { value: "contact", label: "Contacts", Icon: Contact, sources: ["contacts"] },
  { value: "table", label: "Tables", Icon: Table2, sources: ["tabular"] },
  { value: "calendar", label: "Calendar files", Icon: Calendar, sources: ["ics"] },
  { value: "analyst", label: "Added by an analyst", Icon: UserPen, sources: ["manual"] },
];

/** The `sources` request parameter for a choice (none for Any). */
export function groupSources(value: MentionSourceGroup): MentionSource[] | undefined {
  return SOURCE_GROUPS.find((group) => group.value === value)?.sources;
}

/**
 * "Source: Email headers": only names with at least one mention from that kind of source. The same menu
 * holds "Include promotional mail" (off by default): items whose only evidence is mail the client itself
 * filed under promotions, updates, social or forums drop out. That choice shows only when the datasets carry
 * those labels.
 */
export function MentionSourceFilter({
  datasetIds,
  value,
  onChange,
  excludeSourceTags,
  onExcludeSourceTagsChange,
}: {
  datasetIds: string[];
  value: MentionSourceGroup;
  onChange: (value: MentionSourceGroup) => void;
  excludeSourceTags: string[] | undefined;
  onExcludeSourceTagsChange: (excludeSourceTags: string[] | undefined) => void;
}) {
  const { data: facets } = useSourceFacets(datasetIds);
  const present = HIDEABLE_SOURCE_TAGS.filter((tag) => facets?.sourceTags?.some((facet) => facet.value === tag));
  const includePromotional = !excludeSourceTags?.length;
  const current = SOURCE_GROUPS.find((source) => source.value === value) ?? SOURCE_GROUPS[0];

  return (
    <FilterPill
      label="Source"
      icon={current.Icon}
      summary={value === "any" ? undefined : current.label}
      onClear={() => onChange("any")}
      menu
      contentClassName="w-60"
    >
      <FilterChoice value={value} options={SOURCE_GROUPS} onChange={onChange} />
      {present.length > 0 && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuCheckboxItem
            checked={includePromotional}
            onCheckedChange={(checked) => onExcludeSourceTagsChange(checked ? undefined : HIDEABLE_SOURCE_TAGS)}
            onSelect={(event) => event.preventDefault()}
            className="items-start text-xs"
            title={SOURCE_ORIGIN}
          >
            <Megaphone size={12} className="mt-0.5" />
            <span>
              Include promotional mail
              <span className="block text-[11px] text-muted-foreground">
                Names seen only in mail filed under {present.join(", ")}
              </span>
            </span>
          </DropdownMenuCheckboxItem>
        </>
      )}
    </FilterPill>
  );
}
