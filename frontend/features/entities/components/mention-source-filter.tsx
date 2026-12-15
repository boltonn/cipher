"use client";

import { FilterGroup, type FilterOption } from "@/components/filter-group";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SOURCE_ORIGIN } from "@/features/search/components/source-filter";
import { useSourceFacets } from "@/features/search/hooks/use-source-facets";
import {
  Calendar,
  ChevronDown,
  Contact,
  FileText,
  IdCard,
  Layers,
  Mail,
  Megaphone,
  Signature,
  Table2,
  UserPen,
} from "lucide-react";

/**
 * The mail client's non-personal inbox categories (Gmail tabs). Always sent whole (matches the backend's
 * `HIDEABLE_SOURCE_TAGS`), so the review lists read their precounted figures.
 */
export const HIDEABLE_SOURCE_TAGS = ["promotions", "updates", "social", "forums"];

/** A mention's source: the kind of extractor (`mention.extractor`) that found the name. */
export type MentionSource =
  | "any"
  | "text"
  | "emailHeader"
  | "emailSignature"
  | "identityDocument"
  | "contact"
  | "table"
  | "calendar"
  | "analyst";

const SOURCES: (FilterOption<MentionSource> & { extractors?: string[] })[] = [
  { value: "any", label: "Any", Icon: Layers },
  { value: "text", label: "Text", Icon: FileText, extractors: ["nerd", "llm", "membership"] },
  { value: "emailHeader", label: "Email headers", Icon: Mail, extractors: ["email_headers"] },
  { value: "emailSignature", label: "Email signatures", Icon: Signature, extractors: ["signature"] },
  { value: "identityDocument", label: "Identity documents", Icon: IdCard, extractors: ["iddoc"] },
  { value: "contact", label: "Contacts", Icon: Contact, extractors: ["contacts"] },
  { value: "table", label: "Tables", Icon: Table2, extractors: ["tabular"] },
  { value: "calendar", label: "Calendar files", Icon: Calendar, extractors: ["ics"] },
  { value: "analyst", label: "Added by an analyst", Icon: UserPen, extractors: ["manual"] },
];

/** The `extractors` request parameter for a choice (none for Any). */
export function sourceExtractors(value: MentionSource): string[] | undefined {
  return SOURCES.find((source) => source.value === value)?.extractors;
}

/**
 * "Source [Email headers ▾]": only names with at least one mention from that kind of source. The same menu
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
  value: MentionSource;
  onChange: (value: MentionSource) => void;
  excludeSourceTags: string[] | undefined;
  onExcludeSourceTagsChange: (excludeSourceTags: string[] | undefined) => void;
}) {
  const { data: facets } = useSourceFacets(datasetIds);
  const present = HIDEABLE_SOURCE_TAGS.filter((tag) => facets?.sourceTags?.some((facet) => facet.value === tag));
  const includePromotional = !excludeSourceTags?.length;
  const current = SOURCES.find((source) => source.value === value) ?? SOURCES[0];

  return (
    <FilterGroup label="Source">
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label="Source"
          className="flex h-7 items-center gap-1.5 rounded-[min(var(--radius-md),10px)] border border-input px-2 text-xs font-medium outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {current.Icon && <current.Icon size={12} className="shrink-0" />}
          {current.label}
          {present.length > 0 && includePromotional && <span className="text-muted-foreground">+ promotional</span>}
          <ChevronDown size={14} className="shrink-0 opacity-50" />
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-60">
          <DropdownMenuRadioGroup value={value} onValueChange={(next) => onChange(next as MentionSource)}>
            {SOURCES.map((source) => (
              <DropdownMenuRadioItem key={source.value} value={source.value} className="text-xs">
                {source.Icon && <source.Icon size={12} />}
                {source.label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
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
        </DropdownMenuContent>
      </DropdownMenu>
    </FilterGroup>
  );
}
