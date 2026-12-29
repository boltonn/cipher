"use client";

import { cn } from "@/lib/utils";
import {
  Braces,
  Brackets,
  Calendar,
  ChevronRight,
  CircleDashed,
  Hash,
  List,
  ToggleLeft,
  Type,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { isModelOutput, type FieldKind, type SchemaField } from "../lib/openapi";

const KIND_ICONS: Record<FieldKind, LucideIcon> = {
  string: Type,
  number: Hash,
  boolean: ToggleLeft,
  date: Calendar,
  enum: List,
  object: Braces,
  array: Brackets,
  map: Braces,
  any: CircleDashed,
};

/** Four columns when the table is wide enough; else key and type side by side, with the rest under them. */
const GRID =
  "grid grid-cols-2 gap-x-4 gap-y-1 @2xl:grid-cols-[minmax(0,3fr)_minmax(0,2.5fr)_minmax(0,3fr)_minmax(0,6fr)]";
const UNDER = "col-span-2 pl-5 @2xl:col-span-1 @2xl:pl-0";

function TypePill({ field }: { field: SchemaField }) {
  const Icon = KIND_ICONS[field.kind];
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5">
      <span className="inline-flex min-w-0 items-center gap-1 rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-foreground">
        <Icon size={11} className="shrink-0 text-muted-foreground" />
        <span className="truncate" title={field.label}>
          {field.label}
        </span>
      </span>
      {field.nullable && <span className="shrink-0 font-mono text-[11px] text-muted-foreground">| null</span>}
    </span>
  );
}

function FieldRow({ field, depth }: { field: SchemaField; depth: number }) {
  const expandable = !!field.fields?.length || !!field.enumValues?.length;
  const [open, setOpen] = useState(false);
  const modelOutput = isModelOutput(field.key);

  return (
    <div className="border-t border-border/60 first:border-t-0">
      <div
        role={expandable ? "button" : undefined}
        tabIndex={expandable ? 0 : undefined}
        aria-expanded={expandable ? open : undefined}
        onClick={expandable ? () => setOpen((v) => !v) : undefined}
        onKeyDown={
          expandable
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  setOpen((v) => !v);
                }
              }
            : undefined
        }
        className={cn(GRID, "items-start px-3 py-2.5", expandable && "cursor-pointer hover:bg-muted/30")}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <ChevronRight
            size={13}
            className={cn(
              "shrink-0 text-muted-foreground transition-transform",
              !expandable && "invisible",
              open && "rotate-90"
            )}
          />
          <span
            className={cn("truncate font-mono text-[13px]", modelOutput ? "text-annotation" : "text-foreground")}
            title={modelOutput ? `${field.key} — model output` : field.key}
          >
            {field.key}
          </span>
          {field.required && (
            <span className="shrink-0 text-[11px] text-destructive" title="Required">
              *
            </span>
          )}
        </div>
        <TypePill field={field} />
        <div className={cn(UNDER, "min-w-0 empty:hidden @2xl:empty:block")}>
          {field.example !== undefined && (
            <span className="block truncate font-mono text-[12px] leading-5 text-foreground" title={field.example}>
              {field.example}
            </span>
          )}
        </div>
        <div className={cn(UNDER, "min-w-0 text-sm text-muted-foreground")}>
          {field.description ?? <span className="italic text-muted-foreground/60">No description</span>}
          {field.defaultValue && (
            <span className="ml-2 font-mono text-[11px] text-muted-foreground/80">default {field.defaultValue}</span>
          )}
        </div>
      </div>

      {expandable && open && (
        <div className="pb-3 pl-7 pr-3">
          {field.fields?.length ? (
            <SchemaTable fields={field.fields} depth={depth + 1} />
          ) : (
            <div className="rounded-md border border-border">
              <div className="border-b border-border bg-muted/30 px-3 py-1.5 text-[11px] font-medium text-muted-foreground">
                Values
              </div>
              <div className="flex flex-wrap gap-1.5 p-3">
                {field.enumValues?.map((value) => (
                  <span
                    key={value}
                    className="rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-foreground"
                  >
                    {value}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Read-only field table: key, type, example and description per field; objects, arrays and enums expand in place. */
export function SchemaTable({
  fields,
  depth = 0,
  scrollsBody = false,
}: {
  fields: SchemaField[];
  depth?: number;
  /** Fill the parent's height: the header row stays, the rows scroll under it. */
  scrollsBody?: boolean;
}) {
  return (
    <div
      className={cn(
        "@container overflow-hidden rounded-md border border-border",
        depth === 0 && "rounded-lg",
        scrollsBody && "flex min-h-0 flex-col"
      )}
    >
      <div
        className={cn(
          GRID,
          "border-b border-border bg-muted/30 px-3 py-1.5 text-[11px] font-medium text-muted-foreground"
        )}
      >
        <span className="pl-5">Key</span>
        <span>Type</span>
        <span className="hidden @2xl:block">Example</span>
        <span className="hidden @2xl:block">Description</span>
      </div>
      <div className={cn(scrollsBody && "min-h-0 overflow-y-auto")}>
        {fields.map((field) => (
          <FieldRow key={field.key} field={field} depth={depth} />
        ))}
      </div>
    </div>
  );
}
