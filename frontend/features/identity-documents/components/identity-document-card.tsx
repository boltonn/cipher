"use client";

import { identityDocumentsService } from "@/features/identity-documents/api";
import { IDENTITY_DOCUMENT_TYPE_LABELS, type IdentityDocument } from "@/features/identity-documents/types";
import { Check } from "lucide-react";

/** One identity document as a thumbnail card: type, country, number and how it was read. */
export function IdentityDocumentCard({ document, onOpen }: { document: IdentityDocument; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full gap-3 rounded-lg border border-border bg-card p-2 text-left transition-colors hover:border-primary/50"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
      <img
        src={identityDocumentsService.imageUrl(document.id, 240)}
        alt=""
        loading="lazy"
        className="h-16 w-24 shrink-0 rounded border border-border object-cover"
      />
      <div className="min-w-0 space-y-0.5 text-xs">
        <div className="font-medium text-foreground">
          {IDENTITY_DOCUMENT_TYPE_LABELS[document.documentType]}
          {document.issuingCountry && <span className="text-muted-foreground"> · {document.issuingCountry}</span>}
        </div>
        {document.documentNumber && <div className="font-mono text-foreground">{document.documentNumber}</div>}
        <div className="flex items-center gap-1 text-muted-foreground">
          {document.isMrzValid && <Check size={11} className="text-primary" />}
          {document.isCorrected ? "Corrected" : document.isMrzValid ? "MRZ checks pass" : "Read by model"}
          {document.dateOfExpiry && ` · expires ${document.dateOfExpiry}`}
        </div>
      </div>
    </button>
  );
}
