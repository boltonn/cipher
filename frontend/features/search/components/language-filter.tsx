"use client";

import { Command, CommandGroup, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { languageName } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { Check, ChevronDown, Languages, X } from "lucide-react";
import { useState } from "react";
import { useLanguageFacets } from "../hooks/use-language-facets";
import type { SearchFilters } from "../types";

const ORIGIN = "Detected per passage by `cipher detect-language` (a model's call, not a field in the data).";

interface LanguageFilterProps {
  datasetIds: string[];
  filters: SearchFilters;
  onFiltersChange: (filters: SearchFilters) => void;
}

/** Only passages detected as any of the chosen languages. Hidden until languages have been detected. */
export function LanguageFilter({ datasetIds, filters, onFiltersChange }: LanguageFilterProps) {
  const [open, setOpen] = useState(false);
  const { data: facets = [] } = useLanguageFacets(datasetIds);
  const selected = filters.languages ?? [];
  const setSelected = (languages: string[]) =>
    onFiltersChange({ ...filters, languages: languages.length ? languages : undefined });
  const toggle = (code: string) =>
    setSelected(selected.includes(code) ? selected.filter((other) => other !== code) : [...selected, code]);

  if (!selected.length && facets.length < 2) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5" title={ORIGIN}>
      <span className="flex items-center gap-1 pr-0.5 text-[11px] font-medium text-muted-foreground/70">
        <Languages className="h-3 w-3 text-annotation" /> Language
      </span>
      {selected.map((code) => (
        <span
          key={code}
          className="flex h-7 items-center gap-1 rounded-md border border-annotation/40 bg-annotation/10 pl-2 text-xs font-medium"
        >
          {languageName(code)}
          <button
            type="button"
            aria-label={`Remove ${languageName(code)}`}
            onClick={() => toggle(code)}
            className="flex h-full items-center rounded-r-md px-1.5 hover:bg-foreground/5"
          >
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger className="flex h-7 items-center gap-1 rounded-md border border-border px-2 text-xs text-muted-foreground hover:text-foreground">
          {selected.length ? "Or…" : "Any"}
          <ChevronDown className="h-3 w-3 opacity-60" />
        </PopoverTrigger>
        <PopoverContent align="start" className="w-64 p-0">
          <p className="border-b border-border px-3 py-2 text-[11px] text-muted-foreground">
            Detected per passage, so one email can count under two languages.
          </p>
          <Command>
            <CommandList>
              <CommandGroup>
                {facets.map(({ value, fileCount }) => (
                  <CommandItem key={value} value={value} onSelect={() => toggle(value)} className="gap-2 text-xs">
                    <span
                      className={cn(
                        "flex size-4 shrink-0 items-center justify-center rounded border",
                        selected.includes(value)
                          ? "border-foreground/30 bg-secondary text-secondary-foreground"
                          : "border-border text-transparent"
                      )}
                    >
                      <Check className="size-3" />
                    </span>
                    <span className="flex-1 truncate">{languageName(value)}</span>
                    <span className="text-[11px] tabular-nums text-muted-foreground">{fileCount.toLocaleString()}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}
