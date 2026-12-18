"use client";

import { Pagination } from "@/components/pagination";
import { RestrictedEvidenceNote, useHasRestrictedEvidence } from "@/features/entities/components/restricted-evidence";
import { Section } from "@/features/entities/components/section";
import { DocumentConflictCard } from "@/features/identity-documents/components/document-conflict-card";
import { IdentityDocumentCard } from "@/features/identity-documents/components/identity-document-card";
import { IdentityDocumentDialog } from "@/features/identity-documents/components/identity-document-dialog";
import { useDocumentConflicts, useIdentityDocuments } from "@/features/identity-documents/hooks/use-identity-documents";
import { IdCard } from "lucide-react";
import { useState } from "react";

/** One row of document cards. */
const DOCUMENTS_PAGE_SIZE = 3;

/** A person's identity documents as cards, and where they disagree; nothing renders when they have none. */
export function PersonIdentityDocuments({ personId }: { personId: string }) {
  const [page, setPage] = useState(1);
  const { data, isFetching } = useIdentityDocuments({ personId, page, limit: DOCUMENTS_PAGE_SIZE });
  const { data: conflicts = [] } = useDocumentConflicts({ personId });
  const [openId, setOpenId] = useState<string | null>(null);
  const documents = data?.data ?? [];
  const hasRestricted = useHasRestrictedEvidence(personId, "identityDocument");
  if (!documents.length && !hasRestricted) return null;
  return (
    <Section id="identity-documents" title="Identity documents" icon={<IdCard size={14} className="text-primary" />}>
      {conflicts.map((conflict) => (
        <DocumentConflictCard
          key={conflict.personId}
          conflict={conflict}
          onOpen={setOpenId}
          showPerson={false}
          className="mb-3"
        />
      ))}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {documents.map((document) => (
          <IdentityDocumentCard key={document.id} document={document} onOpen={() => setOpenId(document.id)} />
        ))}
      </div>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={data?.total ?? 0}
        itemsPerPage={DOCUMENTS_PAGE_SIZE}
        onPageChange={setPage}
        isLoading={isFetching}
        className="mt-2 pb-0"
      />
      <RestrictedEvidenceNote entityId={personId} kind="identityDocument" className="mt-3" />
      <IdentityDocumentDialog documentId={openId} onOpenChange={(open) => !open && setOpenId(null)} />
    </Section>
  );
}
