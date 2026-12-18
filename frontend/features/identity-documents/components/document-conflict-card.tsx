"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { facesService } from "@/features/faces/api";
import { identityDocumentsService } from "@/features/identity-documents/api";
import { entityAttributesKey } from "@/features/entities/hooks/use-entity-attributes";
import { useIdentityDocumentReview } from "@/features/identity-documents/hooks/use-identity-documents";
import { useUpdatePerson } from "@/features/persons/hooks/use-persons";
import { useQueryClient } from "@tanstack/react-query";
import {
  IDENTITY_DOCUMENT_TYPE_LABELS,
  type DocumentConflict,
  type IdentityDocument,
  type IdentityDocumentFields,
} from "@/features/identity-documents/types";
import { cn } from "@/lib/utils";
import { ArrowLeftRight, Check } from "lucide-react";
import Link from "next/link";
import { entityLabel } from "@/features/entities/lib/entity-label";

const FIELD_LABELS: Partial<Record<keyof IdentityDocumentFields, string>> = {
  dateOfBirth: "Date of birth",
  sex: "Sex",
  placeOfBirth: "Place of birth",
};

/** Month spelled out, so a day/month swap is visible at a glance. */
function fieldValue(document: IdentityDocument, field: keyof IdentityDocumentFields) {
  const value = document[field];
  if (field === "dateOfBirth" && typeof value === "string") {
    return new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, {
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  }
  if (typeof value === "string") return value.charAt(0).toUpperCase() + value.slice(1);
  return "—";
}

/** `1961-03-09` → `1961-09-03`; null when the swap isn't a date (day above 12) or changes nothing. */
function swapDayAndMonth(value: string | null | undefined) {
  const [year, month, day] = (value ?? "").split("-");
  if (!day || Number(day) > 12 || day === month) return null;
  return `${year}-${day}-${month}`;
}

/** Unchecked documents whose date of birth matches another document's with day and month swapped. */
function swappable(conflict: DocumentConflict) {
  if (!conflict.fields.includes("dateOfBirth")) return [];
  const dates = new Set(conflict.documents.map((document) => document.dateOfBirth));
  return conflict.documents.flatMap((document) => {
    const swapped = swapDayAndMonth(document.dateOfBirth);
    return swapped && dates.has(swapped) && !document.fields.dateOfBirth?.isValid ? [{ document, swapped }] : [];
  });
}

/**
 * The value most of the documents give a field (strictly more than half of those that state it, at least two),
 * or null when there is no clear majority.
 */
function majorityValue(conflict: DocumentConflict, field: keyof IdentityDocumentFields) {
  const counts = new Map<string, number>();
  for (const document of conflict.documents) {
    const value = document[field];
    if (typeof value === "string" && value) counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  const stated = [...counts.values()].reduce((sum, count) => sum + count, 0);
  const [value, count] = [...counts.entries()].sort((a, b) => b[1] - a[1])[0] ?? [null, 0];
  return value && count >= 2 && count * 2 > stated ? { value, count, stated } : null;
}

/**
 * Per field, the value a clear majority of the documents give, when no document stating another value has it
 * confirmed by the MRZ (that one would more likely be right). Dates the day-and-month swap explains are left to that
 * fix.
 */
function majorityFixes(conflict: DocumentConflict) {
  const isSwapped = swappable(conflict).length > 0;
  return conflict.fields.flatMap((field) => {
    const majority = majorityValue(conflict, field);
    if (!majority || (field === "dateOfBirth" && isSwapped)) return [];
    const isOutvotedChecked = conflict.documents.some(
      (document) => document[field] && document[field] !== majority.value && document.fields[field]?.isValid === true
    );
    return isOutvotedChecked ? [] : [{ field, ...majority }];
  });
}

/** Stores the majority value on the person: the analyst's choice, which settles the field without editing a document. */
function UseMajority({
  conflict,
  field,
  value,
  count,
  stated,
}: {
  conflict: DocumentConflict;
  field: keyof IdentityDocumentFields;
  value: string;
  count: number;
  stated: number;
}) {
  const queryClient = useQueryClient();
  const updatePerson = useUpdatePerson(conflict.personId, () => {
    queryClient.invalidateQueries({ queryKey: ["identity-documents"] });
    queryClient.invalidateQueries({ queryKey: entityAttributesKey(conflict.personId) });
  });
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={updatePerson.isPending}
      onClick={() => updatePerson.mutate({ [field]: value })}
    >
      <Check size={13} /> Use {fieldValue({ ...conflict.documents[0], [field]: value }, field)} as the{" "}
      {(FIELD_LABELS[field] ?? field).toLowerCase()}
      <span className="text-muted-foreground">
        ({count} of {stated} documents)
      </span>
    </Button>
  );
}

function SwapDates({ document, swapped }: { document: IdentityDocument; swapped: string }) {
  const { correct } = useIdentityDocumentReview(document.id);
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={correct.isPending}
      onClick={() =>
        correct.mutate({
          fields: { ...document, dateOfBirth: swapped },
          changed: ["dateOfBirth"],
        })
      }
    >
      <ArrowLeftRight size={13} /> Swap day and month on the{" "}
      {IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType].toLowerCase()}
    </Button>
  );
}

/** What the portraits say about the disagreement, from the face model (annotation colour). */
function PortraitVerdict({ conflict }: { conflict: DocumentConflict }) {
  if (conflict.isSameFace == null) {
    return <p className="text-[11px] text-muted-foreground">No two portraits to compare.</p>;
  }
  const score = (conflict.portraitSimilarity ?? 0).toFixed(2);
  return (
    <p className="text-[11px] text-annotation">
      {conflict.isSameFace
        ? `The portraits show the same face (${score}), so one document is probably misread. Open it and correct the field.`
        : `The portraits look like different people (${score}). These may be two people merged into one.`}
    </p>
  );
}

/**
 * A person whose identity documents disagree on date of birth, sex or place of birth: each document with its portrait and
 * the values it states. Clicking a document opens it for correction; once the documents agree, the card goes.
 */
export function DocumentConflictCard({
  conflict,
  onOpen,
  showPerson = true,
  className,
}: {
  conflict: DocumentConflict;
  onOpen: (documentId: string) => void;
  showPerson?: boolean;
  className?: string;
}) {
  const fixes = majorityFixes(conflict);
  const majorities = Object.fromEntries(conflict.fields.map((field) => [field, majorityValue(conflict, field)?.value]));
  return (
    <div className={cn("space-y-3 rounded-lg border border-destructive/30 bg-card p-3", className)}>
      <div className="flex flex-wrap items-center gap-2">
        {showPerson && (
          <Link
            href={`/entities/${conflict.personId}`}
            className="text-sm font-medium text-foreground hover:text-primary"
          >
            {entityLabel(conflict.personName)}
          </Link>
        )}
        {conflict.fields.map((field) => (
          <Badge key={field} variant="outline" className="border-destructive/40 text-[11px] text-destructive">
            {FIELD_LABELS[field] ?? field} differs
          </Badge>
        ))}
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {conflict.documents.map((document) => (
          <button
            key={document.id}
            type="button"
            onClick={() => onOpen(document.id)}
            className="flex gap-3 rounded-md border border-border p-2 text-left hover:border-primary/50 hover:bg-muted/40"
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
            <img
              src={
                document.faceId
                  ? facesService.getFaceThumbnailUrl(document.faceId, 96)
                  : identityDocumentsService.imageUrl(document.id, 160)
              }
              alt=""
              loading="lazy"
              className={cn(
                "h-14 shrink-0 rounded border border-border object-cover",
                document.faceId ? "w-12" : "w-20"
              )}
            />
            <div className="min-w-0 space-y-0.5 text-xs">
              <p className="font-medium text-foreground">
                {IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType]}
                {document.issuingCountry && <span className="text-muted-foreground"> · {document.issuingCountry}</span>}
              </p>
              {conflict.fields.map((field) => (
                <p key={field} className="text-muted-foreground">
                  {FIELD_LABELS[field] ?? field}:{" "}
                  <span
                    className={cn(
                      "font-medium",
                      majorities[field] && document[field] && document[field] !== majorities[field]
                        ? "text-destructive"
                        : "text-foreground"
                    )}
                  >
                    {fieldValue(document, field)}
                  </span>
                  {document.fields[field]?.isValid && <span className="ml-1 text-primary">MRZ checked</span>}
                </p>
              ))}
            </div>
          </button>
        ))}
      </div>
      <PortraitVerdict conflict={conflict} />
      {fixes.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-[11px] text-muted-foreground">
            Most of the documents agree. If the odd one out is misread, open it and correct it; if it reads right but is
            wrong, store the majority value on the person.
          </p>
          {fixes.map((fix) => (
            <UseMajority key={fix.field} conflict={conflict} {...fix} />
          ))}
        </div>
      )}
      {swappable(conflict).length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-[11px] text-muted-foreground">
            The dates are the same with day and month swapped, the usual misreading of a numeric date.
          </p>
          {swappable(conflict).map(({ document, swapped }) => (
            <SwapDates key={document.id} document={document} swapped={swapped} />
          ))}
        </div>
      )}
    </div>
  );
}
