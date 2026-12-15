"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { identityDocumentsService } from "@/features/identity-documents/api";
import {
  useIdentityDocument,
  useIdentityDocumentReview,
  useMrzCheck,
} from "@/features/identity-documents/hooks/use-identity-documents";
import {
  IDENTITY_DOCUMENT_TYPE_LABELS,
  IDENTITY_DOCUMENT_TYPES,
  type DocumentField,
  type IdentityDocument,
  type IdentityDocumentFields,
  type MrzCheck,
  type MrzCheckResult,
} from "@/features/identity-documents/types";
import { cn, humanize } from "@/lib/utils";
import { Check, ChevronLeft, ChevronRight, ExternalLink, RotateCcw, RotateCw, Undo2, X } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";

type TextField = Exclude<keyof IdentityDocumentFields, "documentType" | "sex" | "isSpecimen" | "details">;

const DOCUMENT_FIELDS: { name: TextField; label: string; type?: "date" }[] = [
  { name: "documentNumber", label: "Document number" },
  { name: "issuingCountry", label: "Issuing country" },
  { name: "issuingAuthority", label: "Issuing authority" },
  { name: "personalNumber", label: "Personal number" },
  { name: "dateOfIssue", label: "Date of issue", type: "date" },
  { name: "dateOfExpiry", label: "Date of expiry", type: "date" },
];

const HOLDER_FIELDS: { name: TextField; label: string; type?: "date" }[] = [
  { name: "surname", label: "Surname" },
  { name: "givenNames", label: "Given names" },
  { name: "surnameNative", label: "Surname (native script)" },
  { name: "givenNamesNative", label: "Given names (native script)" },
  { name: "surnameMrz", label: "Surname (MRZ)" },
  { name: "givenNamesMrz", label: "Given names (MRZ)" },
  { name: "nationality", label: "Nationality" },
  { name: "dateOfBirth", label: "Date of birth", type: "date" },
  { name: "placeOfBirth", label: "Place of birth" },
];

const SOURCE_LABELS: Record<DocumentField["source"], string> = {
  mrz: "MRZ",
  llm: "Read by model",
  ocr: "Caption",
  user: "Corrected",
};

/** Where a value came from; machine-read sources are amber, an analyst's value is plain. */
function SourceTag({ field }: { field?: DocumentField }) {
  if (!field) return null;
  const isUser = field.source === "user";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-0.5 text-[11px]",
        isUser ? "text-muted-foreground" : "text-annotation"
      )}
    >
      {field.isValid === true && <Check size={11} />}
      {field.isValid === false && <X size={11} className="text-destructive" />}
      {SOURCE_LABELS[field.source]}
      {field.isValid === false && " · check failed"}
    </span>
  );
}

/** The field's value against the MRZ check digit covering it, re-checked as it is edited. */
function FieldCheck({ check, mrzValue, value }: { check?: MrzCheck; mrzValue?: string; value: string }) {
  if (!check) return null;
  const differs = !!mrzValue && mrzValue.replace(/\s/g, "").toUpperCase() !== value.replace(/\s/g, "").toUpperCase();
  return (
    <span className={cn("text-[11px]", check.isValid ? "text-muted-foreground" : "text-destructive")}>
      {check.isValid ? (
        <span className="inline-flex items-center gap-0.5">
          <Check size={11} /> MRZ check digit {check.digit} matches
        </span>
      ) : check.computed ? (
        `MRZ check digit is ${check.digit}, this value gives ${check.computed}`
      ) : (
        "Can't be written in an MRZ"
      )}
      {differs && <span className="text-muted-foreground"> · MRZ reads {mrzValue}</span>}
    </span>
  );
}

function FieldInput({
  label,
  type,
  value,
  field,
  isEdited,
  onChange,
  check,
  mrzValue,
}: {
  label: string;
  type?: "date";
  value: string;
  field?: DocumentField;
  isEdited: boolean;
  onChange: (value: string) => void;
  check?: MrzCheck;
  mrzValue?: string;
}) {
  const isMachine = !!field && field.source !== "user" && !isEdited;
  return (
    <label className="flex flex-col gap-1">
      <span className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
        {label}
        {isEdited ? <span className="text-[11px] text-primary">Edited</span> : <SourceTag field={field} />}
      </span>
      <Input
        type={type ?? "text"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        autoComplete="off"
        className={cn("h-8 text-sm", isMachine && "border-annotation/50 bg-annotation/5")}
      />
      {field?.otherValue && !isEdited && (
        <span className="text-[11px] text-muted-foreground">Also read: {field.otherValue}</span>
      )}
      <FieldCheck check={check} mrzValue={mrzValue} value={value} />
    </label>
  );
}

/** The MRZ lines, editable, with every check digit re-checked as they change and any characters repaired. */
function MrzPanel({
  text,
  isEdited,
  checked,
  canApply,
  onChange,
  onApply,
}: {
  text: string;
  isEdited: boolean;
  checked?: MrzCheckResult;
  canApply: boolean;
  onChange: (text: string) => void;
  onApply: () => void;
}) {
  const failed = checked?.mrzChecks.filter((c) => !c.isValid).length ?? 0;
  return (
    <div className="space-y-2 rounded-lg border border-border bg-muted/30 p-3">
      <div className="flex items-center gap-2 text-xs font-medium text-foreground">
        MRZ {checked?.mrzFormat && <span className="text-muted-foreground">· {checked.mrzFormat.toUpperCase()}</span>}
        {checked?.error ? (
          <Badge className="h-5 bg-destructive/15 text-[11px] text-destructive">Can&apos;t be read</Badge>
        ) : checked?.isMrzValid ? (
          <Badge className="h-5 bg-primary/15 text-[11px] text-primary">Every check passes</Badge>
        ) : (
          checked && (
            <Badge className="h-5 bg-destructive/15 text-[11px] text-destructive">
              {failed} {failed === 1 ? "check fails" : "checks fail"}
            </Badge>
          )
        )}
        {isEdited && <span className="text-[11px] font-normal text-primary">Edited</span>}
        {canApply && (
          <Button variant="outline" size="sm" className="ml-auto h-6 px-2 text-[11px]" onClick={onApply}>
            Use MRZ values
          </Button>
        )}
      </div>
      <Textarea
        value={text}
        onChange={(e) => onChange(e.target.value)}
        rows={Math.max(2, text.split("\n").length)}
        spellCheck={false}
        autoComplete="off"
        aria-label="MRZ lines"
        placeholder="Type or paste the MRZ lines"
        className="min-h-0 resize-none bg-card font-mono text-[12px] leading-5 uppercase"
      />
      {checked?.error && <p className="text-[11px] text-destructive">{checked.error}</p>}
      {checked && !checked.error && (
        <div className="flex flex-wrap gap-1.5">
          {checked.mrzChecks.map((check) => (
            <span
              key={check.check}
              title={`Line ${check.line ?? "?"}, check digit at position ${(check.digitPosition ?? 0) + 1}`}
              className={cn(
                "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px]",
                check.isValid ? "border-border text-muted-foreground" : "border-destructive/40 text-destructive"
              )}
            >
              {check.isValid ? <Check size={11} /> : <X size={11} />}
              {humanize(check.check)}
              {!check.isValid && ` · printed ${check.digit}, should be ${check.computed}`}
            </span>
          ))}
        </div>
      )}
      {checked && checked.mrzRepairs.length > 0 && (
        <p className="text-[11px] text-annotation">
          Repaired:{" "}
          {checked.mrzRepairs
            .map((r) => `line ${r.line} position ${r.position + 1} ${r.read}→${r.repaired}`)
            .join(", ")}
        </p>
      )}
    </div>
  );
}

const CHECKED_FIELDS = ["documentNumber", "personalNumber", "dateOfBirth", "dateOfExpiry"] as const;
const MRZ_FIELDS = [
  "documentNumber",
  "personalNumber",
  "issuingCountry",
  "nationality",
  "surnameMrz",
  "givenNamesMrz",
  "dateOfBirth",
  "dateOfExpiry",
  "sex",
] as const;

function DocumentReview({ document }: { document: IdentityDocument }) {
  const [edits, setEdits] = useState<Partial<IdentityDocumentFields>>({});
  const { correct, reject, restore } = useIdentityDocumentReview(document.id);
  const current = { ...document, ...edits };
  const isEdited = (name: keyof IdentityDocumentFields) => name in edits;
  const set = <K extends keyof IdentityDocumentFields>(name: K, value: IdentityDocumentFields[K]) =>
    setEdits((prev) => ({ ...prev, [name]: value }));
  const changed = Object.keys(edits) as (keyof IdentityDocumentFields)[];
  const isBusy = correct.isPending || reject.isPending || restore.isPending;

  const [mrzText, setMrzText] = useState(document.mrz ?? "");
  const [turn, setTurn] = useState(0);
  const isMrzEdited = mrzText !== (document.mrz ?? "");
  const checkRequest = useDeferredValue({
    mrz: mrzText,
    fields: {
      documentType: current.documentType,
      isSpecimen: current.isSpecimen,
      details: {},
      ...Object.fromEntries(CHECKED_FIELDS.map((name) => [name, current[name] || null])),
    },
  });
  const { data: liveCheck } = useMrzCheck(checkRequest);
  const checked = mrzText.trim() ? liveCheck : undefined;
  const mrzValues = checked && !checked.error ? checked.values : {};
  const differing = MRZ_FIELDS.filter((name) => mrzValues[name] && mrzValues[name] !== (current[name] ?? ""));
  const applyMrzValues = () =>
    setEdits((prev) => ({ ...prev, ...Object.fromEntries(differing.map((name) => [name, mrzValues[name]])) }));
  const discard = () => {
    setEdits({});
    setMrzText(document.mrz ?? "");
  };

  const save = () => {
    const { documentType, isSpecimen, details, sex } = current;
    const fields: IdentityDocumentFields = {
      documentType,
      isSpecimen,
      details,
      sex,
    };
    for (const { name } of [...DOCUMENT_FIELDS, ...HOLDER_FIELDS]) {
      fields[name] = current[name] || null;
    }
    correct.mutate(
      { fields, changed, mrz: isMrzEdited ? mrzText : undefined },
      {
        onSuccess: (saved) => {
          setEdits({});
          setMrzText(saved.mrz ?? "");
        },
      }
    );
  };

  const textInputs = (specs: typeof DOCUMENT_FIELDS) =>
    specs.map(({ name, label, type }) => (
      <FieldInput
        key={name}
        label={label}
        type={type}
        value={current[name] ?? ""}
        field={document.fields[name]}
        isEdited={isEdited(name)}
        onChange={(value) => set(name, value)}
        check={checked?.fieldChecks[name]}
        mrzValue={mrzValues[name]}
      />
    ));

  return (
    <div className="grid min-h-0 flex-1 gap-4 overflow-hidden md:grid-cols-[minmax(0,1fr)_26rem]">
      <div className="relative flex min-h-0 items-center justify-center overflow-hidden rounded-lg border border-border bg-muted/30">
        {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
        <img
          src={identityDocumentsService.imageUrl(document.id)}
          alt={IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType]}
          className="max-h-full max-w-full object-contain transition-transform"
          style={{ transform: `rotate(${turn}deg)${turn % 180 ? " scale(0.7)" : ""}` }}
        />
        <div className="absolute right-2 top-2 flex gap-1">
          <Button
            size="icon"
            variant="secondary"
            className="size-7"
            aria-label="Rotate left"
            title="Rotate left"
            onClick={() => setTurn((value) => (value + 270) % 360)}
          >
            <RotateCcw size={14} />
          </Button>
          <Button
            size="icon"
            variant="secondary"
            className="size-7"
            aria-label="Rotate right"
            title="Rotate right"
            onClick={() => setTurn((value) => (value + 90) % 360)}
          >
            <RotateCw size={14} />
          </Button>
        </div>
      </div>
      <div className="flex min-h-0 flex-col gap-4 overflow-y-auto pr-1">
        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1">
            <span className="flex items-center justify-between text-xs text-muted-foreground">
              Document type
              {isEdited("documentType") ? (
                <span className="text-[11px] text-primary">Edited</span>
              ) : (
                <SourceTag field={document.fields.documentType} />
              )}
            </span>
            <Select
              value={current.documentType}
              onValueChange={(v) => set("documentType", v as IdentityDocumentFields["documentType"])}
            >
              <SelectTrigger className="h-8 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {IDENTITY_DOCUMENT_TYPES.map((t) => (
                  <SelectItem key={t} value={t}>
                    {IDENTITY_DOCUMENT_TYPE_LABELS[t]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="flex items-center justify-between text-xs text-muted-foreground">
              Sex
              {isEdited("sex") ? (
                <span className="text-[11px] text-primary">Edited</span>
              ) : (
                <SourceTag field={document.fields.sex} />
              )}
            </span>
            <Select
              value={current.sex ?? "none"}
              onValueChange={(v) => set("sex", v === "none" ? null : (v as IdentityDocumentFields["sex"]))}
            >
              <SelectTrigger className="h-8 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Not stated</SelectItem>
                <SelectItem value="female">Female</SelectItem>
                <SelectItem value="male">Male</SelectItem>
                <SelectItem value="unspecified">Unspecified (X)</SelectItem>
              </SelectContent>
            </Select>
          </label>
        </div>

        <section className="space-y-2">
          <h3 className="text-xs font-semibold text-foreground">Holder</h3>
          <div className="grid grid-cols-2 gap-3">{textInputs(HOLDER_FIELDS)}</div>
        </section>
        <section className="space-y-2">
          <h3 className="text-xs font-semibold text-foreground">Document</h3>
          <div className="grid grid-cols-2 gap-3">{textInputs(DOCUMENT_FIELDS)}</div>
        </section>

        {Object.keys(document.details).length > 0 && (
          <section className="space-y-1">
            <h3 className="text-xs font-semibold text-foreground">Other fields</h3>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
              {Object.entries(document.details).map(([key, value]) => (
                <div key={key} className="contents">
                  <dt className="text-muted-foreground">{key.replaceAll("_", " ")}</dt>
                  <dd className="text-foreground">{value}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        <MrzPanel
          text={mrzText}
          isEdited={isMrzEdited}
          checked={checked}
          canApply={differing.length > 0}
          onChange={setMrzText}
          onApply={applyMrzValues}
        />

        <div className="sticky bottom-0 flex items-center gap-2 border-t border-border bg-card pt-3">
          {document.dateRejected ? (
            <Button variant="outline" size="sm" disabled={isBusy} onClick={() => restore.mutate()} className="gap-1.5">
              <Undo2 size={13} /> Restore
            </Button>
          ) : (
            <Button variant="outline" size="sm" disabled={isBusy} onClick={() => reject.mutate()}>
              Not an identity document
            </Button>
          )}
          <span className="ml-auto flex items-center gap-2">
            {(changed.length > 0 || isMrzEdited) && (
              <Button variant="ghost" size="sm" onClick={discard}>
                Discard
              </Button>
            )}
            <Button size="sm" disabled={(!changed.length && !isMrzEdited) || isBusy} onClick={save}>
              Save corrections
            </Button>
          </span>
        </div>
      </div>
    </div>
  );
}

/** One identity document: its page beside every field, editable, with previous / next through a list. */
export function IdentityDocumentDialog({
  documentId,
  onOpenChange,
  onPrevious,
  onNext,
}: {
  documentId: string | null;
  onOpenChange: (open: boolean) => void;
  onPrevious?: () => void;
  onNext?: () => void;
}) {
  const { data: document } = useIdentityDocument(documentId);
  return (
    <Dialog open={!!documentId} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[calc(100vh-3rem)] flex-col gap-3 border-border bg-card sm:max-w-[min(90rem,calc(100vw-3rem))]">
        <DialogHeader className="shrink-0 flex-row items-start gap-3 space-y-0 pr-8">
          <div className="min-w-0 flex-1">
            <DialogTitle className="truncate normal-case">
              {document
                ? `${IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType]}${
                    document.personName ? ` · ${document.personName}` : ""
                  }`
                : "Identity document"}
            </DialogTitle>
            <DialogDescription className="truncate text-xs">
              {[
                document?.filePath,
                document && document.pageNumber > 1 && `page ${document.pageNumber}`,
                document?.isCorrected && "corrected",
                document?.dateRejected && "not an identity document",
              ]
                .filter(Boolean)
                .join(" · ")}
            </DialogDescription>
          </div>
          <span className="flex shrink-0 items-center gap-1">
            <Button
              size="icon"
              variant="ghost"
              disabled={!onPrevious}
              onClick={onPrevious}
              aria-label="Previous document"
              className="h-8 w-8"
            >
              <ChevronLeft size={14} />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              disabled={!onNext}
              onClick={onNext}
              aria-label="Next document"
              className="h-8 w-8"
            >
              <ChevronRight size={14} />
            </Button>
            {document?.personId && (
              <Button asChild variant="outline" size="sm" className="h-8 gap-1.5 text-xs">
                <Link href={`/entities/${document.personId}`}>
                  Open person <ExternalLink size={12} />
                </Link>
              </Button>
            )}
            {document?.fileId && (
              <Button asChild variant="outline" size="sm" className="h-8 gap-1.5 text-xs">
                <Link href={`/files/${document.fileId}`}>
                  Open file <ExternalLink size={12} />
                </Link>
              </Button>
            )}
          </span>
        </DialogHeader>
        {document && <DocumentReview key={document.id} document={document} />}
      </DialogContent>
    </Dialog>
  );
}
