"use client";

import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import type { Person, SexType } from "@/features/persons/types";
import { cn, formatCalendarDate } from "@/lib/utils";
import { TriangleAlert } from "lucide-react";

/** Values to keep for one-value fields the merging people disagree on (sent as the merge's `choices`). */
export interface MergeChoices {
  dateOfBirth?: string;
  sex?: SexType;
  placeOfBirth?: string;
}

type ChoiceField = keyof MergeChoices;
type MergingPerson = Pick<Person, "id" | "name" | "dateOfBirth" | "sex" | "placeOfBirth">;

const FIELD_LABELS: Record<ChoiceField, string> = {
  dateOfBirth: "Date of birth",
  sex: "Sex",
  placeOfBirth: "Place of birth",
};

function valueLabel(field: ChoiceField, value: string): string {
  if (field === "dateOfBirth") {
    return formatCalendarDate(value);
  }
  if (field === "placeOfBirth") return value;
  return value.charAt(0).toUpperCase() + value.slice(1);
}

/** Fields where the people being merged hold more than one value, with who holds each. */
export function mergeConflicts(people: MergingPerson[]) {
  return (Object.keys(FIELD_LABELS) as ChoiceField[]).flatMap((field) => {
    const byValue = new Map<string, string[]>();
    for (const person of people) {
      const value = person[field];
      if (!value) continue;
      byValue.set(value, [...(byValue.get(value) ?? []), person.name || "Unnamed"]);
    }
    return byValue.size > 1
      ? [
          {
            field,
            options: [...byValue].map(([value, holders]) => ({
              value,
              holders,
            })),
          },
        ]
      : [];
  });
}

/** Whether every conflicting field has a chosen value. */
export function choicesComplete(people: MergingPerson[], choices: MergeChoices): boolean {
  return mergeConflicts(people).every(({ field }) => choices[field] != null);
}

/**
 * Asks which value to keep when the people being merged disagree on a one-value field
 * (date of birth, sex, place of birth). Renders nothing when they agree.
 */
export function MergeConflictChoices({
  people,
  choices,
  onChange,
}: {
  people: MergingPerson[];
  choices: MergeChoices;
  onChange: (choices: MergeChoices) => void;
}) {
  const conflicts = mergeConflicts(people);
  if (conflicts.length === 0) return null;

  return (
    <div className="space-y-2.5 rounded-lg border border-destructive/40 bg-destructive/5 p-3">
      <p className="flex items-center gap-1.5 text-xs font-medium text-foreground">
        <TriangleAlert size={13} className="text-destructive" />
        These records disagree. Choose what the merged person keeps.
      </p>
      {conflicts.map(({ field, options }) => (
        <div key={field} className="space-y-1">
          <p className="text-[11px] text-muted-foreground">{FIELD_LABELS[field]}</p>
          <ButtonGroup>
            {options.map(({ value, holders }) => {
              const selected = choices[field] === value;
              return (
                <Button
                  key={value}
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-pressed={selected}
                  title={holders.join(", ")}
                  onClick={() => onChange({ ...choices, [field]: value })}
                  className={cn(
                    "h-8 border-border text-xs",
                    selected
                      ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                      : "bg-muted/40 text-muted-foreground hover:text-foreground"
                  )}
                >
                  {valueLabel(field, value)}
                  <span className="max-w-28 truncate text-[11px] opacity-70">{holders.join(", ")}</span>
                </Button>
              );
            })}
          </ButtonGroup>
        </div>
      ))}
    </div>
  );
}
