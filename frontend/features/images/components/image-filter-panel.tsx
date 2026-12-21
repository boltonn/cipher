"use client";

import { DateRangePicker } from "@/components/date-range-picker";
import { NumberStepper } from "@/components/ui/number-stepper";
import { useImageFiletypes, useImageTags } from "@/features/images/api";
import { FOUND_IN_OPTIONS } from "@/features/search/types";
import { ImageFilters } from "@/features/images/hooks/use-search-controller";
import { TagFilterCombobox } from "@/features/tags/components/tag-filter-combobox";
import { DEFAULT_MIN_TAG_SCORE, hasTagFilters } from "@/features/tags/tag-filter";
import { cn } from "@/lib/utils";
import { Filter, X } from "lucide-react";
import React from "react";

export function hasActiveImageFilters(params: ImageFilters): boolean {
  return !!(
    params.dateFrom ||
    params.dateTo ||
    params.filetypes?.length ||
    params.foundIn?.length ||
    hasTagFilters(params) ||
    (params.minSimilarity ?? 0) > 0
  );
}

interface ImageFilterPanelProps {
  params: ImageFilters;
  setParams: React.Dispatch<React.SetStateAction<ImageFilters>>;
  isSimilarityMode: boolean;
  className?: string;
}

/** Filter controls -- rendered as a collapsible bar directly below the image search bar. */
export const ImageFilterPanel: React.FC<ImageFilterPanelProps> = ({
  params,
  setParams,
  isSimilarityMode,
  className,
}) => {
  const { data: filetypes } = useImageFiletypes();
  const { data: imageTags } = useImageTags();

  const hasActiveFilters = hasActiveImageFilters(params);

  const updateParam = <K extends keyof ImageFilters>(key: K, value: ImageFilters[K]) => {
    setParams((prev) => ({ ...prev, [key]: value }));
  };

  const clearAllFilters = () => {
    setParams({
      limit: params.limit,
      sortOrder: "desc",
      minSimilarity: 0,
    });
  };

  return (
    <div
      className={cn(
        "w-full bg-muted/40 backdrop-blur-2xl rounded-3xl border border-border shadow-[0_8px_32px_0_rgba(0,0,0,0.8)] p-6",
        className
      )}
    >
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-2.5 text-muted-foreground">
          <Filter size={14} />
          <h3 className="text-[11px] font-semibold uppercase tracking-wide">Filters</h3>
        </div>
        {hasActiveFilters && (
          <button
            type="button"
            onClick={clearAllFilters}
            className="text-xs font-medium text-destructive/70 hover:text-destructive flex items-center gap-1 transition-colors"
          >
            <X size={11} /> Reset
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-x-8 gap-y-6">
        {/* Date Taken */}
        <div className="flex flex-col gap-3 min-w-0">
          <span className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground">Date Taken</span>
          <DateRangePicker
            className="h-9"
            placeholder="Any date"
            value={{ from: params.dateFrom, to: params.dateTo }}
            onChange={({ from, to }) => {
              setParams((prev) => ({ ...prev, dateFrom: from, dateTo: to }));
            }}
          />
        </div>

        {/* File Types */}
        <div className="flex flex-col gap-3 min-w-0">
          <span className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground">File Types</span>
          <div className="flex min-h-9 flex-wrap content-start items-center gap-2">
            {(filetypes ?? []).map((ft) => {
              const active = params.filetypes?.includes(ft);
              return (
                <button
                  key={ft}
                  type="button"
                  onClick={() => {
                    const current = params.filetypes ?? [];
                    const next = active ? current.filter((t) => t !== ft) : [...current, ft];
                    updateParam("filetypes", next.length ? next : undefined);
                  }}
                  className={cn(
                    "h-7 rounded-lg border px-2.5 text-[11px] font-bold uppercase transition-all",
                    active
                      ? "bg-primary/20 border-primary/40 text-primary"
                      : "bg-transparent border-border text-muted-foreground hover:text-foreground hover:border-foreground/20"
                  )}
                >
                  {ft}
                </button>
              );
            })}
            {filetypes?.length === 0 && (
              <span className="text-[11px] text-muted-foreground italic self-center">No file types found</span>
            )}
          </div>
        </div>

        {/* Source */}
        <div className="flex flex-col gap-3 min-w-0">
          <span className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground">Source</span>
          <div className="flex min-h-9 flex-wrap content-start items-center gap-2">
            {FOUND_IN_OPTIONS.map((option) => {
              const active = params.foundIn?.includes(option.value);
              return (
                <button
                  key={option.value}
                  type="button"
                  title={option.title}
                  onClick={() => {
                    const current = params.foundIn ?? [];
                    const next = active ? current.filter((way) => way !== option.value) : [...current, option.value];
                    updateParam("foundIn", next.length ? next : undefined);
                  }}
                  className={cn(
                    "h-7 rounded-lg border px-2.5 text-[11px] font-medium transition-all",
                    active
                      ? "bg-primary/20 border-primary/40 text-primary"
                      : "bg-transparent border-border text-muted-foreground hover:text-foreground hover:border-foreground/20"
                  )}
                >
                  {option.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Tags */}
        <div className="flex flex-col gap-3 min-w-0">
          <span className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground">Tags</span>
          <TagFilterCombobox
            value={params}
            onChange={(tagFilters) => setParams((prev) => ({ ...prev, ...tagFilters }))}
            options={imageTags}
            showVerified
          />
          {hasTagFilters(params) && params.isVerified !== true && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-muted-foreground">Predicted at least</span>
              <NumberStepper
                label="minimum tag score"
                unit="%"
                max={100}
                step={5}
                value={Math.round((params.minTagScore ?? DEFAULT_MIN_TAG_SCORE) * 100)}
                onCommit={(v) => updateParam("minTagScore", v / 100)}
              />
            </div>
          )}
        </div>
      </div>

      {/* Similarity */}
      <div className="mt-6 pt-6 border-t border-border flex flex-col gap-2 max-w-md">
        <div className="flex items-center justify-between gap-2">
          <span
            className={cn(
              "text-[11px] font-bold uppercase tracking-wide",
              isSimilarityMode ? "text-primary" : "text-muted-foreground"
            )}
          >
            Min similarity
          </span>
          <NumberStepper
            label="minimum similarity"
            unit="%"
            max={100}
            step={5}
            value={Math.round((params.minSimilarity ?? 0) * 100)}
            onCommit={(v) => updateParam("minSimilarity", v / 100)}
            disabled={!isSimilarityMode}
          />
        </div>
        {!isSimilarityMode && (
          <span className="text-[11px] text-muted-foreground italic">
            Only applies to similarity searches (text, image, or find-similar)
          </span>
        )}
      </div>
    </div>
  );
};
