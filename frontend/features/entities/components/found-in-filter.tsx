import { FilterGroup, type FilterOption, FilterSelect } from "@/components/filter-group";
import { Calendar, FileText, IdCard, Layers, Mail, Signature, Table2, UserPen, Contact } from "lucide-react";

/** Where a name was found, as the extractors (`mention.extractor`) that found it. */
export type FoundIn =
  | "anywhere"
  | "text"
  | "emailHeader"
  | "emailSignature"
  | "identityDocument"
  | "contact"
  | "table"
  | "calendar"
  | "analyst";

const SOURCES: (FilterOption<FoundIn> & { extractors?: string[] })[] = [
  { value: "anywhere", label: "Anywhere", Icon: Layers },
  { value: "text", label: "Text", Icon: FileText, extractors: ["nerd", "llm", "membership"] },
  { value: "emailHeader", label: "Email headers", Icon: Mail, extractors: ["email_headers"] },
  { value: "emailSignature", label: "Email signatures", Icon: Signature, extractors: ["signature"] },
  { value: "identityDocument", label: "Identity documents", Icon: IdCard, extractors: ["iddoc"] },
  { value: "contact", label: "Contacts", Icon: Contact, extractors: ["contacts"] },
  { value: "table", label: "Tables", Icon: Table2, extractors: ["tabular"] },
  { value: "calendar", label: "Calendar files", Icon: Calendar, extractors: ["ics"] },
  { value: "analyst", label: "Added by an analyst", Icon: UserPen, extractors: ["manual"] },
];

/** The `extractors` request parameter for a choice (none for Anywhere). */
export function foundInExtractors(value: FoundIn): string[] | undefined {
  return SOURCES.find((source) => source.value === value)?.extractors;
}

/** "Found in [Email headers ▾]": only names found at least once in that kind of source. */
export function FoundInFilter({ value, onChange }: { value: FoundIn; onChange: (value: FoundIn) => void }) {
  return (
    <FilterGroup label="Found in" title="Only names found at least once in this kind of source">
      <FilterSelect label="Found in" value={value} options={SOURCES} onChange={onChange} />
    </FilterGroup>
  );
}
