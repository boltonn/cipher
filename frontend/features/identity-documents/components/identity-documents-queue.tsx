"use client";

import { EmptyState } from "@/components/empty-state";
import { PageError } from "@/components/page-loading";
import { Pagination } from "@/components/pagination";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { identityDocumentsService } from "@/features/identity-documents/api";
import { IdentityDocumentDialog } from "@/features/identity-documents/components/identity-document-dialog";
import { useIdentityDocuments } from "@/features/identity-documents/hooks/use-identity-documents";
import {
  IDENTITY_DOCUMENT_TYPE_LABELS,
  type IdentityDocument,
  type IdentityDocumentListParams,
} from "@/features/identity-documents/types";
import { cn } from "@/lib/utils";
import { Check, IdCard, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

const STATUSES = [
  { isRejected: false, label: "Documents" },
  { isRejected: true, label: "Not documents" },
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
  const [params, setParams] = useState<Omit<IdentityDocumentListParams, "datasetIds">>({
    isRejected: false,
    page: 1,
    limit: 25,
  });
  const { data, isPending, isFetching, isError, refetch } = useIdentityDocuments({
    ...params,
    datasetIds,
  });
  const rows = data?.data ?? [];
  const [openId, setOpenId] = useState<string | null>(null);
  const openIndex = rows.findIndex((r) => r.id === openId);

  return (
    <div className="space-y-4">
      <ButtonGroup>
        {STATUSES.map(({ isRejected, label }) => (
          <Button
            key={label}
            variant="outline"
            size="sm"
            aria-pressed={params.isRejected === isRejected}
            onClick={() => setParams((prev) => ({ ...prev, page: 1, isRejected }))}
            className={cn(
              "h-10 border-border text-xs",
              params.isRejected === isRejected
                ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                : "bg-muted/40 text-muted-foreground hover:text-foreground"
            )}
          >
            {label}
          </Button>
        ))}
      </ButtonGroup>

      {isError ? (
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
        <>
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
                  <TableRow
                    key={row.id}
                    className="cursor-pointer"
                    onClick={() => setOpenId(row.id)}
                  >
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
                      {row.isSpecimen && (
                        <span className="ml-2 text-[11px] text-muted-foreground">specimen</span>
                      )}
                    </TableCell>
                    <TableCell className="text-xs">
                      {IDENTITY_DOCUMENT_TYPE_LABELS[row.documentType]}
                      {row.issuingCountry && (
                        <span className="text-muted-foreground"> · {row.issuingCountry}</span>
                      )}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {row.documentNumber ?? "—"}
                      {row.isCorrected && (
                        <span className="ml-2 font-sans text-[11px] text-muted-foreground">
                          corrected
                        </span>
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
          <Pagination
            currentPage={params.page}
            totalItems={data?.total ?? 0}
            itemsPerPage={params.limit}
            onPageChange={(page) => setParams((prev) => ({ ...prev, page }))}
            isLoading={isFetching}
          />
        </>
      )}

      <IdentityDocumentDialog
        documentId={openId}
        onOpenChange={(open) => !open && setOpenId(null)}
        onPrevious={openIndex > 0 ? () => setOpenId(rows[openIndex - 1].id) : undefined}
        onNext={
          openIndex >= 0 && openIndex < rows.length - 1
            ? () => setOpenId(rows[openIndex + 1].id)
            : undefined
        }
      />
    </div>
  );
}
