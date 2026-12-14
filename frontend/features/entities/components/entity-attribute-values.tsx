"use client";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { AttributeValue, EntityAttributeValues } from "@/features/entities/types";
import { useCountryName } from "@/features/locations/components/country-select";
import { cn } from "@/lib/utils";
import { Check, FileText } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Dates with the month spelled out (a day/month swap is the conflict this view exists to show), countries by name. */
function useAttributeDisplay() {
  const countryName = useCountryName();
  return (name: string, value: string) =>
    name === "date_of_birth" && /^\d{4}-\d{2}-\d{2}$/.test(value)
      ? new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, {
          day: "numeric",
          month: "short",
          year: "numeric",
          timeZone: "UTC",
        })
      : name === "sex"
        ? sentence(value)
        : name === "nationality"
          ? (countryName(value) ?? value)
          : value;
}

/**
 * One attribute of an entity as a labelled tile: the stored value, else what the files give it (annotation colour,
 * not stored yet), else "Unknown". When the data has values, the value opens a popover listing each one with the
 * files behind it and `onUse` to store it (one-value attributes) or add / remove it (nationality). A one-value
 * attribute (date of birth, sex, place of birth) with two values and none stored is a conflict -- a misread, a typo
 * in the source, or two people merged -- and storing one settles it.
 */
export function AttributeField({
  label,
  name,
  stored,
  attribute,
  onUse,
  isSaving,
}: {
  label: string;
  /** The attribute key, e.g. `place_of_birth`. */
  name: string;
  /** The entity's stored value(s), raw (ISO date, `male`). */
  stored: string[];
  /** What the data gives this attribute, when it gives anything. */
  attribute?: EntityAttributeValues;
  onUse?: (attribute: string, value: string) => void;
  isSaving?: boolean;
}) {
  const attributeDisplay = useAttributeDisplay();
  const found = attribute?.values ?? [];
  const isConflicting = stored.length === 0 && !!attribute?.isConflicting;
  const isUnstored = stored.length === 0 && found.length > 0;
  const shown = stored.length ? stored : isConflicting ? [] : found.map((value) => value.value);
  const text = shown.map((value) => attributeDisplay(name, value)).join(", ");

  const value = isConflicting ? (
    <span className="text-destructive">{found.length} values found</span>
  ) : text ? (
    <span className={isUnstored ? "text-annotation" : "text-foreground"}>{text}</span>
  ) : (
    <span className="font-normal italic text-muted-foreground">Unknown</span>
  );

  return (
    <div className="min-w-0 bg-card px-3.5 py-2.5">
      <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 truncate text-sm font-medium">
        {attribute && found.length ? (
          <Popover>
            <PopoverTrigger className="max-w-full truncate text-left underline decoration-muted-foreground/50 decoration-dotted underline-offset-4 hover:decoration-foreground">
              {value}
            </PopoverTrigger>
            <PopoverContent align="start" className="w-96">
              <AttributeValuesList
                attribute={attribute}
                name={name}
                stored={stored}
                isConflicting={isConflicting}
                onUse={onUse}
                isSaving={isSaving}
              />
            </PopoverContent>
          </Popover>
        ) : (
          value
        )}
      </dd>
    </div>
  );
}

function AttributeValuesList({
  attribute,
  name,
  stored,
  isConflicting,
  onUse,
  isSaving,
}: {
  attribute: EntityAttributeValues;
  name: string;
  stored: string[];
  isConflicting: boolean;
  onUse?: (attribute: string, value: string) => void;
  isSaving?: boolean;
}) {
  const attributeDisplay = useAttributeDisplay();
  const status = isConflicting
    ? "Only one can be right: a misread, a typo in the file, or two people merged. Check the files, then use the right one."
    : stored.length === 0
      ? "Found in the files, not stored on this person yet."
      : attribute.isOneValue && attribute.values.length > 1
        ? "Settled: the checked value is stored on this person."
        : "Checked values are stored on this person.";
  return (
    <div className="space-y-2">
      <p className={cn("text-[11px]", isConflicting ? "text-destructive" : "text-muted-foreground")}>{status}</p>
      <ul className="space-y-1.5">
        {attribute.values.map((value) => {
          const isChosen = stored.includes(value.value);
          return (
            <ValueRow
              key={value.value}
              label={attributeDisplay(name, value.value)}
              value={value}
              isChosen={isChosen}
              action={attribute.isOneValue ? "Use this value" : isChosen ? "Remove" : "Add"}
              onUse={
                onUse && !(attribute.isOneValue && isChosen) ? () => onUse(attribute.attribute, value.value) : undefined
              }
              isSaving={isSaving}
            />
          );
        })}
      </ul>
    </div>
  );
}

function ValueRow({
  label,
  value,
  isChosen,
  action,
  onUse,
  isSaving,
}: {
  label: string;
  value: AttributeValue;
  isChosen: boolean;
  action: string;
  onUse?: () => void;
  isSaving?: boolean;
}) {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <li className="space-y-1">
      <div className="flex items-center gap-2 text-xs">
        <span className={cn("font-medium", isChosen ? "text-foreground" : "text-annotation")}>{label}</span>
        {isChosen && <Check size={12} className="text-primary" aria-label="Stored value" />}
        <button
          type="button"
          onClick={() => setIsOpen(!isOpen)}
          className="text-[11px] text-muted-foreground hover:text-foreground"
        >
          {value.fileCount === 1 ? "1 file" : `${value.fileCount} files`}
        </button>
        {onUse && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto h-6 px-2 text-[11px]"
            onClick={onUse}
            disabled={isSaving}
          >
            {action}
          </Button>
        )}
      </div>
      {isOpen && (
        <ul className="space-y-0.5 pl-2">
          {value.files.map((file) => (
            <li key={file.id}>
              <Link
                href={`/files/${file.id}`}
                className="flex min-w-0 items-center gap-1.5 text-[11px] text-muted-foreground hover:text-foreground"
              >
                <FileText size={11} className="shrink-0" />
                <span className="truncate font-mono">{file.path}</span>
              </Link>
            </li>
          ))}
          {value.fileCount > value.files.length && (
            <li className="text-[11px] text-muted-foreground">and {value.fileCount - value.files.length} more</li>
          )}
        </ul>
      )}
    </li>
  );
}
