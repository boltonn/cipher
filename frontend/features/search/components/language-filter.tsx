"use client";

import { FilterPill, FilterTree, treeSummary } from "@/components/filter-group";
import { languageName } from "@/lib/languages";
import { Languages } from "lucide-react";
import { useLanguageFacets } from "../hooks/use-language-facets";
import type { SearchFilters } from "../types";

const ORIGIN = "Detected per passage by `cipher detect-language` (a model's call, not a field in the data).";

interface LanguageFilterProps {
  datasetIds: string[];
  filters: SearchFilters;
  onFiltersChange: (filters: SearchFilters) => void;
  defaultOpen?: boolean;
}

/** "Language: Russian, Farsi" -- only passages detected as any of these (a model's call, so annotation-tinted). */
export function LanguageFilter({ datasetIds, filters, onFiltersChange, defaultOpen }: LanguageFilterProps) {
  const { data: facets = [] } = useLanguageFacets(datasetIds);
  const nodes = facets.map(({ value, fileCount }) => ({ value, label: languageName(value), count: fileCount }));
  const selection = { groups: filters.languages ?? [], items: [] };
  const setLanguages = (languages: string[]) =>
    onFiltersChange({ ...filters, languages: languages.length ? languages : undefined });

  return (
    <FilterPill
      label="Language"
      icon={Languages}
      tone="annotation"
      title={ORIGIN}
      summary={treeSummary(nodes, selection)}
      onClear={() => setLanguages([])}
      defaultOpen={defaultOpen}
      menu
    >
      <FilterTree
        nodes={nodes}
        selection={selection}
        onChange={({ groups }) => setLanguages(groups)}
        heading="Detected per passage: one email can count under two"
      />
    </FilterPill>
  );
}
