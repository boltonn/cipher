"use client";

import { DatePicker } from "@/components/date-picker";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CountrySelect } from "@/features/locations/components/country-select";
import { SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { TagFilterCombobox } from "@/features/tags/components/tag-filter-combobox";
import {
  SELECTOR_SUBTYPE_LABELS,
  SELECTOR_TYPE_LABELS,
  SELECTOR_TYPES,
  selectorSubtypesOf,
  type EntityType,
  type SelectorSubtype,
  type SelectorType,
} from "@/features/entities/types";
import { CalendarRange, Fingerprint, RotateCcw, X } from "lucide-react";
import { useState } from "react";

export interface EntityFilters {
  entityType?: EntityType;
  selectorType?: SelectorType;
  /** platform / network within the selector kind (Instagram, Bitcoin) */
  selectorSubtype?: SelectorSubtype;
  country?: string;
  /** true = a country is known, false = none is (a phone written without its country code) */
  hasCountry?: boolean;
  tags?: string[];
  negativeTags?: string[];
  dobFrom?: string;
  dobTo?: string;
}

export const EMPTY_ENTITY_FILTERS: EntityFilters = {};

const ALL = "__all__";

/** Filters that only make sense once an entity type is chosen. */
function hasTypeScopedFilter(f: EntityFilters) {
  return (
    !!f.selectorType ||
    !!f.selectorSubtype ||
    !!f.country ||
    f.hasCountry !== undefined ||
    !!f.tags?.length ||
    !!f.negativeTags?.length ||
    !!f.dobFrom ||
    !!f.dobTo
  );
}

/** Any refinement beyond the bare entity-type scope. */
export function entityRefinementsActive(f: EntityFilters) {
  return hasTypeScopedFilter(f);
}

export function entityFiltersActive(f: EntityFilters) {
  return !!f.entityType || entityRefinementsActive(f);
}

interface EntitySearchFiltersProps {
  value: EntityFilters;
  onChange: (next: EntityFilters) => void;
  /** true when a text query is also active; makes the Clear button show */
  queryActive?: boolean;
  /** clears filters AND the text query */
  onClear?: () => void;
}

/**
 * The row of refinements under the search bar. The entity-type scope lives in
 * the search bar itself; this bar shows whichever type-specific fields apply,
 * so the controls on screen always match what the chosen type can be filtered
 * by. A "Clear filters" action appears only once a query or filter is set.
 */
export function EntitySearchFilters({ value, onChange, queryActive, onClear }: EntitySearchFiltersProps) {
  const set = (patch: Partial<EntityFilters>) => onChange({ ...value, ...patch });
  const type = value.entityType;
  const showClear = queryActive || entityFiltersActive(value);
  const hasTypeControls = type === "person" || type === "organization" || type === "location" || type === "selector";

  if (!showClear && !hasTypeControls) return null;

  return (
    <div className="flex flex-wrap items-end gap-x-3 gap-y-3 rounded-xl border border-border/60 bg-muted/20 px-4 py-3">
      {type === "person" && <DobField from={value.dobFrom} to={value.dobTo} onChange={set} />}

      {type === "organization" && (
        <>
          <Field label="Tags" className="w-64">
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
          <Field label="Country" className="w-52">
            <CountrySelect value={value.country} onChange={(country) => set({ country })} />
          </Field>
        </>
      )}

      {type === "location" && (
        <Field label="Country" className="w-52">
          <CountrySelect value={value.country} onChange={(country) => set({ country })} />
        </Field>
      )}

      {type === "selector" && (
        <Field label="Selector kind" className="w-44">
          <Select
            value={value.selectorType ?? ALL}
            onValueChange={(v) =>
              set({ selectorType: v === ALL ? undefined : (v as SelectorType), selectorSubtype: undefined })
            }
          >
            <SelectTrigger className="h-9 w-full bg-muted/40 text-xs">
              <SelectValue placeholder="Any kind" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL} className="text-xs">
                <Fingerprint className="text-muted-foreground" />
                Any kind
              </SelectItem>
              {SELECTOR_TYPES.map((k) => {
                const KindIcon = SELECTOR_TYPE_META[k].Icon;
                return (
                  <SelectItem key={k} value={k} className="text-xs">
                    <KindIcon className="text-muted-foreground" />
                    {SELECTOR_TYPE_LABELS[k]}
                  </SelectItem>
                );
              })}
            </SelectContent>
          </Select>
        </Field>
      )}

      {type === "selector" && value.selectorType && selectorSubtypesOf(value.selectorType).length > 0 && (
        <Field label="Platform" className="w-44">
          <Select
            value={value.selectorSubtype ?? ALL}
            onValueChange={(v) => set({ selectorSubtype: v === ALL ? undefined : (v as SelectorSubtype) })}
          >
            <SelectTrigger className="h-9 w-full bg-muted/40 text-xs">
              <SelectValue placeholder="Any platform" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL} className="text-xs">
                Any platform
              </SelectItem>
              {selectorSubtypesOf(value.selectorType).map((s) => (
                <SelectItem key={s} value={s} className="text-xs">
                  {SELECTOR_SUBTYPE_LABELS[s]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      )}

      {type === "selector" && (
        <>
          <Field label="Country" className="w-52">
            <CountrySelect value={value.country} onChange={(country) => set({ country })} />
          </Field>
          <Field label={value.selectorType === "phone" ? "Country code" : "Country known"} className="w-44">
            <Select
              value={value.hasCountry === undefined ? ALL : value.hasCountry ? "yes" : "no"}
              onValueChange={(v) => set({ hasCountry: v === ALL ? undefined : v === "yes" })}
            >
              <SelectTrigger className="h-9 w-full bg-muted/40 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL} className="text-xs">
                  Any
                </SelectItem>
                <SelectItem value="yes" className="text-xs">
                  {value.selectorType === "phone" ? "Has country code" : "Country known"}
                </SelectItem>
                <SelectItem value="no" className="text-xs">
                  {value.selectorType === "phone" ? "No country code" : "No country"}
                </SelectItem>
              </SelectContent>
            </Select>
          </Field>
        </>
      )}

      {showClear && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => (onClear ? onClear() : onChange({ ...EMPTY_ENTITY_FILTERS }))}
          className="h-9 gap-1.5 self-end px-2 text-[11px] text-muted-foreground hover:text-foreground"
        >
          <RotateCcw size={12} /> Clear filters
        </Button>
      )}
    </div>
  );
}

/**
 * Date-of-birth filter. Starts as a single "on or after" date; the analyst can
 * add an upper bound to turn it into a range.
 */
function DobField({
  from,
  to,
  onChange,
}: {
  from?: string;
  to?: string;
  onChange: (patch: Partial<EntityFilters>) => void;
}) {
  const [expanded, setExpanded] = useState(!!to);
  const [prevTo, setPrevTo] = useState(to);
  if (to !== prevTo) {
    setPrevTo(to);
    if (to) setExpanded(true);
  }
  const range = expanded || !!to;

  return (
    <div className="flex items-end gap-2">
      <Field label={range ? "Born from" : "Date of birth"} className="w-40">
        <DatePicker value={from} onChange={(d) => onChange({ dobFrom: d })} isCalendarDate />
      </Field>
      {range ? (
        <>
          <Field label="Born to" className="w-40">
            <DatePicker value={to} onChange={(d) => onChange({ dobTo: d })} isCalendarDate />
          </Field>
          <button
            type="button"
            aria-label="Remove end date"
            onClick={() => {
              setExpanded(false);
              onChange({ dobTo: undefined });
            }}
            className="mb-2.5 text-muted-foreground hover:text-foreground"
          >
            <X size={14} />
          </button>
        </>
      ) : (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="mb-0.5 flex h-9 items-center gap-1.5 whitespace-nowrap rounded-md border border-dashed border-border/60 px-2.5 text-[11px] text-muted-foreground transition-colors hover:border-border hover:text-foreground"
        >
          <CalendarRange size={13} /> Range
        </button>
      )}
    </div>
  );
}

function Field({
  label,
  hint,
  className,
  children,
}: {
  label: string;
  hint?: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={className}>
      <Label className="mb-1.5 flex items-baseline gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {label}
        {hint && <span className="font-normal normal-case tracking-normal text-muted-foreground/60">{hint}</span>}
      </Label>
      {children}
    </div>
  );
}
