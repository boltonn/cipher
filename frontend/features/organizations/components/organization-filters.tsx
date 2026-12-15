"use client";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import type { EntitySearchParameters } from "@/features/entities/types";
import { CountrySelect } from "@/features/locations/components/country-select";
import { TagFilterCombobox } from "@/features/tags/components/tag-filter-combobox";
import { RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

export type OrganizationFilterValues = Pick<EntitySearchParameters, "tags" | "negativeTags" | "country" | "isVerified">;

export const organizationFiltersActive = (f: OrganizationFilterValues) =>
  !!f.tags?.length || !!f.negativeTags?.length || !!f.country || f.isVerified !== undefined;

interface OrganizationFiltersProps {
  value: OrganizationFilterValues;
  onChange: (next: OrganizationFilterValues) => void;
  /** clears the filters and the name search */
  onClear?: () => void;
  showClear: boolean;
}

/** The refinements under the organizations search bar: tags, country and review state. */
export function OrganizationFilters({ value, onChange, onClear, showClear }: OrganizationFiltersProps) {
  const set = (patch: Partial<OrganizationFilterValues>) => onChange({ ...value, ...patch });

  return (
    <div className="flex flex-wrap items-end gap-x-4 gap-y-3 rounded-xl border border-border/60 bg-muted/20 px-4 py-3">
      <Field label="Tags" className="w-72">
        <TagFilterCombobox
          targetType="entity"
          value={{ tags: value.tags, negativeTags: value.negativeTags }}
          onChange={(next) =>
            set({
              tags: next.tags?.length ? next.tags : undefined,
              negativeTags: next.negativeTags?.length ? next.negativeTags : undefined,
            })
          }
        />
      </Field>
      <Field label="Country" className="w-56">
        <CountrySelect value={value.country} onChange={(country) => set({ country })} />
      </Field>
      <Field label="Review">
        <label className="flex h-9 items-center gap-2 rounded-lg border-2 border-border bg-muted/40 px-3 text-xs text-muted-foreground dark:border">
          <Switch
            size="sm"
            checked={!!value.isVerified}
            onCheckedChange={(on) => set({ isVerified: on || undefined })}
          />
          Verified only
        </label>
      </Field>
      {showClear && (
        <Button
          variant="ghost"
          size="sm"
          onClick={onClear}
          className="ml-auto h-9 gap-1.5 px-2 text-[11px] text-muted-foreground hover:text-foreground"
        >
          <RotateCcw size={12} /> Clear filters
        </Button>
      )}
    </div>
  );
}

function Field({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <div className={className}>
      <Label className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</Label>
      {children}
    </div>
  );
}
