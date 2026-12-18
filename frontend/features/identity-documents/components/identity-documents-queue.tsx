"use client";

import { EmptyState } from "@/components/empty-state";
import { PageError } from "@/components/page-loading";
import { FooterSlotPortal, PagedFooter } from "@/components/page-footer-bar";
import { useFitPage, usePageNumber } from "@/hooks/use-fit-page";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { identityDocumentsService } from "@/features/identity-documents/api";
import { DocumentConflictCard } from "@/features/identity-documents/components/document-conflict-card";
import { IdentityDocumentDialog } from "@/features/identity-documents/components/identity-document-dialog";
import { useDocumentConflicts, useIdentityDocuments } from "@/features/identity-documents/hooks/use-identity-documents";
import {
  IDENTITY_DOCUMENT_TYPE_LABELS,
  type IdentityDocument,
  type IdentityDocumentListParams,
} from "@/features/identity-documents/types";
import { cn } from "@/lib/utils";
import { Check, IdCard, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

type View = "documents" | "disagreeing" | "rejected";

const VIEWS: { view: View; label: string }[] = [
  { view: "documents", label: "Documents" },
  { view: "disagreeing", label: "Disagreeing" },
  { view: "rejected", label: "Not documents" },
];

/** Whose document, from the person it resolved to, else the name it states. */
function holderName(document: IdentityDocument) {
  const printed = [document.givenNames, document.surname].filter(Boolean).join(" ");
  const mrz = [document.givenNamesMrz, document.surnameMrz].filter(Boolean).join(" ");
  return printed || mrz || "—";
}

function MrzStatus({ document }: { document: IdentityDocument }) {
  if (!document.mrz) return <span className="text-muted-foreground">No MRZ</span>;
  return document.isMrzValid ? (
    <span className="inline-flex items-center gap-1 text-primary">
      <Check size={12} /> Checks pass
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-destructive">
      <X size={12} /> Checks failed
    </span>
  );
}

/**
 * Identity documents read from the datasets' images and PDFs: the holder, the number and
 * whether the MRZ checks pass. Each opens beside its fields for correction.
 */
export function IdentityDocumentsQueue({ datasetIds }: { datasetIds: string[] }) {
  const [view, setView] = useState<View>("documents");
  const [params, setParams] = useState<Omit<IdentityDocumentListParams, "datasetIds" | "page" | "limit">>({
    isRejected: false,
  });
  // 53px thumbnail rows under a 40px header
  const [fitRef, fit] = useFitPage({ itemHeight: 53, reserved: 42 });
  const [page, setPage] = usePageNumber(fit.pageSize);
  const { data, isPending, isFetching, isError, refetch } = useIdentityDocuments(
    { ...params, datasetIds, page, limit: fit.pageSize ?? 0 },
    { enabled: view !== "disagreeing" && fit.pageSize !== undefined }
  );
  const conflicts = useDocumentConflicts({ datasetIds });
  const rows = view === "disagreeing" ? [] : (data?.data ?? []);
  const [openId, setOpenId] = useState<string | null>(null);
  const openIndex = rows.findIndex((r) => r.id === openId);
  const showView = (next: View) => {
    setView(next);
    if (next !== "disagreeing") {
      setParams((prev) => ({ ...prev, isRejected: next === "rejected" }));
      setPage(1);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <ButtonGroup>
        {VIEWS.map(({ view: option, label }) => (
          <Button
            key={option}
            variant="outline"
            size="sm"
            aria-pressed={view === option}
            onClick={() => showView(option)}
            className={cn(
              "h-10 border-border text-xs",
              view === option
                ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                : "bg-muted/40 text-muted-foreground hover:text-foreground"
            )}
          >
            {label}
            {option === "disagreeing" && !!conflicts.data?.length && (
              <span className="ml-1.5 rounded-full bg-destructive/15 px-1.5 text-[11px] text-destructive">
                {conflicts.data.length}
              </span>
            )}
          </Button>
        ))}
      </ButtonGroup>

      <div ref={fitRef} className="mb-6 min-h-0 flex-1 overflow-y-auto">
        {view === "disagreeing" ? (
          conflicts.isError ? (
            <PageError
              title="Couldn’t load disagreeing documents"
              body="The request failed. This is usually temporary — try again."
              onRetry={() => conflicts.refetch()}
            />
          ) : !conflicts.isPending && !conflicts.data?.length ? (
            <EmptyState
              icon={IdCard}
              title="No disagreements"
              body="People whose documents give different dates of birth or sexes appear here, those whose portraits match first."
            />
          ) : (
            <div className="space-y-3">
              {conflicts.data?.map((conflict) => (
                <DocumentConflictCard key={conflict.personId} conflict={conflict} onOpen={setOpenId} />
              ))}
            </div>
          )
        ) : isError ? (
          <PageError
            title="Couldn’t load identity documents"
            body="The request failed. This is usually temporary — try again."
            onRetry={() => refetch()}
          />
        ) : !isPending && rows.length === 0 ? (
          <EmptyState
            icon={IdCard}
            title={params.isRejected ? "Nothing marked" : "No identity documents"}
            body={
              params.isRejected
                ? "Documents you mark “not an identity document” appear here."
                : "Identity documents appear here once `read-identity-documents` has read the datasets’ images and PDFs."
            }
          />
        ) : (
          <div className="overflow-hidden rounded-xl border border-border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-20" />
                  <TableHead>Holder</TableHead>
                  <TableHead>Document</TableHead>
                  <TableHead>Number</TableHead>
                  <TableHead className="w-32">MRZ</TableHead>
                  <TableHead>Found in</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow key={row.id} className="cursor-pointer" onClick={() => setOpenId(row.id)}>
                    <TableCell className="py-1.5">
                      {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
                      <img
                        src={identityDocumentsService.imageUrl(row.id, 160)}
                        alt=""
                        loading="lazy"
                        className="h-10 w-16 rounded border border-border object-cover"
                      />
                    </TableCell>
                    <TableCell>
                      {row.personId ? (
                        <Link
                          href={`/entities/${row.personId}`}
                          onClick={(e) => e.stopPropagation()}
                          className="font-medium text-foreground hover:text-primary"
                        >
                          {row.personName ?? holderName(row)}
                        </Link>
                      ) : (
                        <span className="text-foreground">{holderName(row)}</span>
                      )}
                      {row.isSpecimen && <span className="ml-2 text-[11px] text-muted-foreground">specimen</span>}
                    </TableCell>
                    <TableCell className="text-xs">
                      {IDENTITY_DOCUMENT_TYPE_LABELS[row.documentType]}
                      {row.issuingCountry && <span className="text-muted-foreground"> · {row.issuingCountry}</span>}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {row.documentNumber ?? "—"}
                      {row.isCorrected && (
                        <span className="ml-2 font-sans text-[11px] text-muted-foreground">corrected</span>
                      )}
                    </TableCell>
                    <TableCell className="text-xs">
                      <MrzStatus document={row} />
                    </TableCell>
                    <TableCell className="max-w-72 truncate text-xs text-muted-foreground">
                      {row.filePath ?? "—"}
                      {row.pageNumber > 1 && ` · page ${row.pageNumber}`}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
      {view !== "disagreeing" && (
        <FooterSlotPortal>
          <PagedFooter
            currentPage={page}
            totalItems={data?.total ?? 0}
            itemsPerPage={fit.pageSize}
            onPageChange={setPage}
            isLoading={isFetching}
          />
        </FooterSlotPortal>
      )}

      <IdentityDocumentDialog
        documentId={openId}
        onOpenChange={(open) => !open && setOpenId(null)}
        onPrevious={openIndex > 0 ? () => setOpenId(rows[openIndex - 1].id) : undefined}
        onNext={openIndex >= 0 && openIndex < rows.length - 1 ? () => setOpenId(rows[openIndex + 1].id) : undefined}
      />
    </div>
  );
}
