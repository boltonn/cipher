"use client";

import { IdentityDocumentCard } from "@/features/identity-documents/components/identity-document-card";
import { IdentityDocumentDialog } from "@/features/identity-documents/components/identity-document-dialog";
import { useIdentityDocuments } from "@/features/identity-documents/hooks/use-identity-documents";
import { IdCard } from "lucide-react";
import { useState } from "react";

/** Identity documents read from a file's content (any dataset you can see); nothing renders when there are none. */
export function FileIdentityDocuments({ sha256 }: { sha256: string }) {
  const { data } = useIdentityDocuments({ sha256, page: 1, limit: 20 });
  const [openId, setOpenId] = useState<string | null>(null);
  const documents = data?.data ?? [];
  if (!documents.length) return null;
  return (
    <section className="space-y-2 rounded-xl border border-border/50 bg-muted/60 dark:bg-black/40 p-4">
      <div className="flex items-center gap-2">
        <IdCard size={14} className="text-primary" />
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-foreground">Identity documents</h4>
      </div>
      <div className="space-y-2">
        {documents.map((document) => (
          <IdentityDocumentCard key={document.id} document={document} onOpen={() => setOpenId(document.id)} />
        ))}
      </div>
      <IdentityDocumentDialog documentId={openId} onOpenChange={(open) => !open && setOpenId(null)} />
    </section>
  );
}
