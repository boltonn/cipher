"use client";

import { Section } from "@/features/entities/components/section";
import { identityDocumentsService } from "@/features/identity-documents/api";
import { IdentityDocumentDialog } from "@/features/identity-documents/components/identity-document-dialog";
import { useIdentityDocuments } from "@/features/identity-documents/hooks/use-identity-documents";
import { IDENTITY_DOCUMENT_TYPE_LABELS } from "@/features/identity-documents/types";
import { Check, IdCard } from "lucide-react";
import { useState } from "react";

/** A person's identity documents as cards; nothing renders when they have none. */
export function PersonIdentityDocuments({ personId }: { personId: string }) {
  const { data } = useIdentityDocuments({ personId, page: 1, limit: 50 });
  const [openId, setOpenId] = useState<string | null>(null);
  const documents = data?.data ?? [];
  if (!documents.length) return null;
  return (
    <Section
      id="identity-documents"
      title="Identity documents"
      icon={<IdCard size={14} className="text-primary" />}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {documents.map((document) => (
          <button
            key={document.id}
            type="button"
            onClick={() => setOpenId(document.id)}
            className="flex gap-3 rounded-lg border border-border bg-card p-2 text-left transition-colors hover:border-primary/50"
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
                {document.issuingCountry && (
                  <span className="text-muted-foreground"> · {document.issuingCountry}</span>
                )}
              </div>
              {document.documentNumber && (
                <div className="font-mono text-foreground">{document.documentNumber}</div>
              )}
              <div className="flex items-center gap-1 text-muted-foreground">
                {document.isMrzValid && <Check size={11} className="text-primary" />}
                {document.isCorrected
                  ? "Corrected"
                  : document.isMrzValid
                    ? "MRZ checks pass"
                    : "Read by model"}
                {document.dateOfExpiry && ` · expires ${document.dateOfExpiry}`}
              </div>
            </div>
          </button>
        ))}
      </div>
      <IdentityDocumentDialog
        documentId={openId}
        onOpenChange={(open) => !open && setOpenId(null)}
      />
    </Section>
  );
}
