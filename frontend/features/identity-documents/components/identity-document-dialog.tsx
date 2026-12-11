"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { identityDocumentsService } from "@/features/identity-documents/api";
import {
  useIdentityDocument,
  useIdentityDocumentReview,
} from "@/features/identity-documents/hooks/use-identity-documents";
import {
  IDENTITY_DOCUMENT_TYPE_LABELS,
  IDENTITY_DOCUMENT_TYPES,
  type DocumentField,
  type IdentityDocument,
  type IdentityDocumentFields,
} from "@/features/identity-documents/types";
import { cn } from "@/lib/utils";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Undo2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

type TextField = Exclude<
  keyof IdentityDocumentFields,
  "documentType" | "sex" | "isSpecimen" | "details"
>;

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

function FieldInput({
  label,
  type,
  value,
  field,
  isEdited,
  onChange,
}: {
  label: string;
  type?: "date";
  value: string;
  field?: DocumentField;
  isEdited: boolean;
  onChange: (value: string) => void;
}) {
  const isMachine = !!field && field.source !== "user" && !isEdited;
  return (
    <label className="flex flex-col gap-1">
      <span className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
        {label}
        {isEdited ? (
          <span className="text-[11px] text-primary">Edited</span>
        ) : (
          <SourceTag field={field} />
        )}
      </span>
      <Input
        type={type ?? "text"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        autoComplete="off"
        className={cn(
          "h-8 text-sm",
          isMachine && "border-annotation/50 bg-annotation/5"
        )}
      />
      {field?.otherValue && !isEdited && (
        <span className="text-[11px] text-muted-foreground">
          Also read: {field.otherValue}
        </span>
      )}
    </label>
  );
}

/** The MRZ lines as read, with each check digit's result and any characters repaired. */
function MrzPanel({ document }: { document: IdentityDocument }) {
  if (!document.mrz) return null;
  return (
    <div className="space-y-2 rounded-lg border border-border bg-muted/30 p-3">
      <div className="flex items-center gap-2 text-xs font-medium text-foreground">
        MRZ {document.mrzFormat && <span className="text-muted-foreground">· {document.mrzFormat}</span>}
        {document.isMrzValid ? (
          <Badge className="h-5 bg-primary/15 text-[11px] text-primary">Every check passes</Badge>
        ) : (
          <Badge className="h-5 bg-destructive/15 text-[11px] text-destructive">Checks failed</Badge>
        )}
      </div>
      <pre className="overflow-x-auto font-mono text-[12px] leading-5 text-foreground">
        {document.mrz}
      </pre>
      <div className="flex flex-wrap gap-1.5">
        {document.mrzChecks.map((check) => (
          <span
            key={check.check}
            className={cn(
              "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px]",
              check.isValid
                ? "border-border text-muted-foreground"
                : "border-destructive/40 text-destructive"
            )}
          >
            {check.isValid ? <Check size={11} /> : <X size={11} />}
            {check.check.replaceAll("_", " ")}
          </span>
        ))}
      </div>
      {document.mrzRepairs.length > 0 && (
        <p className="text-[11px] text-annotation">
          Repaired:{" "}
          {document.mrzRepairs
            .map((r) => `line ${r.line} position ${r.position + 1} ${r.read}→${r.repaired}`)
            .join(", ")}
        </p>
      )}
    </div>
  );
}

function DocumentReview({ document }: { document: IdentityDocument }) {
  const [edits, setEdits] = useState<Partial<IdentityDocumentFields>>({});
  const { correct, reject, restore } = useIdentityDocumentReview(document.id);
  const current = { ...document, ...edits };
  const isEdited = (name: keyof IdentityDocumentFields) => name in edits;
  const set = <K extends keyof IdentityDocumentFields>(
    name: K,
    value: IdentityDocumentFields[K]
  ) => setEdits((prev) => ({ ...prev, [name]: value }));
  const changed = Object.keys(edits) as (keyof IdentityDocumentFields)[];
  const isBusy = correct.isPending || reject.isPending || restore.isPending;

  const save = () => {
    const { documentType, isSpecimen, details, sex } = current;
    const fields: IdentityDocumentFields = { documentType, isSpecimen, details, sex };
    for (const { name } of [...DOCUMENT_FIELDS, ...HOLDER_FIELDS]) {
      fields[name] = current[name] || null;
    }
    correct.mutate({ fields, changed }, { onSuccess: () => setEdits({}) });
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
      />
    ));

  return (
    <div className="grid min-h-0 flex-1 gap-4 overflow-hidden md:grid-cols-[minmax(0,1fr)_26rem]">
      <div className="flex min-h-0 items-center justify-center overflow-auto rounded-lg border border-border bg-muted/30">
        {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
        <img
          src={identityDocumentsService.imageUrl(document.id)}
          alt={IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType]}
          className="max-h-full max-w-full object-contain"
        />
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
              onValueChange={(v) =>
                set("sex", v === "none" ? null : (v as IdentityDocumentFields["sex"]))
              }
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

        <MrzPanel document={document} />

        <div className="sticky bottom-0 flex items-center gap-2 border-t border-border bg-card pt-3">
          {document.dateRejected ? (
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => restore.mutate()}
              className="gap-1.5"
            >
              <Undo2 size={13} /> Restore
            </Button>
          ) : (
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => reject.mutate()}
            >
              Not an identity document
            </Button>
          )}
          <span className="ml-auto flex items-center gap-2">
            {changed.length > 0 && (
              <Button variant="ghost" size="sm" onClick={() => setEdits({})}>
                Discard
              </Button>
            )}
            <Button size="sm" disabled={!changed.length || isBusy} onClick={save}>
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
            <DialogTitle className="truncate">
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
