"use client";

import { Button } from "@/components/ui/button";
import type { RelationshipType } from "@/features/entities/types";
import { EntityMentionText } from "@/features/entities/components/entity-mention-text";
import { useFile } from "@/features/files/api";
import { useRelationshipEvidence } from "@/features/graph/hooks/use-relationship-evidence";
import type {
  RelationshipEvidence,
  RelationshipEvidenceKind,
} from "@/features/graph/types";
import { cn } from "@/lib/utils";
import { format } from "date-fns";
import {
  ChevronDown,
  Contact,
  FileText,
  Image as ImageIcon,
  Loader2,
  Mail,
  Sheet,
  Sparkles,
  UserCheck,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

const KIND_META: Record<
  RelationshipEvidenceKind,
  { label: string; Icon: LucideIcon; className?: string }
> = {
  extracted: { label: "Read from text", Icon: FileText },
  email: { label: "Email", Icon: Mail },
  sameField: { label: "Listed together", Icon: Contact },
  table: { label: "Table", Icon: Sheet },
  photo: { label: "Photo", Icon: ImageIcon },
  suggestion: {
    label: "Accepted suggestion",
    Icon: Sparkles,
    className: "text-annotation",
  },
  analyst: { label: "Added by an analyst", Icon: UserCheck },
};

/** Kinds whose file text is worth opening in place (the span or header is in it). */
const READABLE: RelationshipEvidenceKind[] = [
  "extracted",
  "email",
  "sameField",
  "suggestion",
];

interface RelationshipEvidenceListProps {
  srcEntityId: string;
  dstEntityId: string;
  relationshipType: RelationshipType;
  className?: string;
}

/**
 * Why a relationship exists: every email, text span, table row, photo or analyst
 * decision behind it, newest first, each file opening in place with both ends
 * highlighted. Ends are as drawn -- a person stands for the addresses they own.
 */
export function RelationshipEvidenceList({
  srcEntityId,
  dstEntityId,
  relationshipType,
  className,
}: RelationshipEvidenceListProps) {
  const {
    data,
    isPending,
    isError,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
  } = useRelationshipEvidence({ srcEntityId, dstEntityId, relationshipType });
  const rows = data?.pages.flatMap((p) => p.data) ?? [];
  const total = data?.pages[0]?.total ?? 0;

  if (isPending) {
    return <Loader2 size={14} className="animate-spin text-muted-foreground" />;
  }
  if (isError) {
    return (
      <p className="text-[11px] text-destructive">
        Couldn&apos;t load the evidence.
      </p>
    );
  }
  if (total === 0) {
    return (
      <p className="text-[11px] italic text-muted-foreground">
        No evidence recorded for this relationship.
      </p>
    );
  }

  return (
    <div className={cn("space-y-1.5", className)}>
      <p className="text-[11px] text-muted-foreground">
        {rows.length < total
          ? `${rows.length} of ${total.toLocaleString()}`
          : total.toLocaleString()}{" "}
        piece{total === 1 ? "" : "s"} of evidence
      </p>
      <ul className="divide-y divide-border/60 overflow-hidden rounded-lg border border-border">
        {rows.map((row, i) => (
          <EvidenceRow
            key={`${row.kind}-${row.fileId ?? "none"}-${i}`}
            row={row}
            entityIds={[srcEntityId, dstEntityId]}
          />
        ))}
      </ul>
      {hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => fetchNextPage()}
          disabled={isFetchingNextPage}
          className="h-7 w-full text-xs text-primary"
        >
          {isFetchingNextPage && (
            <Loader2 size={12} className="mr-2 animate-spin" />
          )}
          Load more
        </Button>
      )}
    </div>
  );
}

function EvidenceRow({
  row,
  entityIds,
}: {
  row: RelationshipEvidence;
  entityIds: string[];
}) {
  const [open, setOpen] = useState(false);
  const meta = KIND_META[row.kind];
  const canOpen = row.fileId != null && READABLE.includes(row.kind);
  const title =
    row.title ??
    (row.kind === "analyst" ? (row.reviewerName ?? "An analyst") : meta.label);
  const facts = [
    meta.label,
    row.detail,
    row.dateObserved && format(new Date(row.dateObserved), "MMM d, yyyy"),
    row.kind !== "analyst" &&
      row.reviewerName &&
      `accepted by ${row.reviewerName}`,
  ].filter(Boolean);

  return (
    <li className="text-xs">
      <div className="flex items-start gap-2 px-2.5 py-2">
        <meta.Icon
          size={13}
          className={cn(
            "mt-0.5 shrink-0 text-muted-foreground",
            meta.className
          )}
        />
        <div className="min-w-0 flex-1 space-y-0.5">
          {row.fileId ? (
            <Link
              href={`/files/${row.fileId}`}
              target="_blank"
              className="block truncate font-medium text-foreground hover:underline"
            >
              {title}
            </Link>
          ) : (
            <span className="block truncate font-medium text-foreground">
              {title}
            </span>
          )}
          <p className="truncate text-[11px] text-muted-foreground">
            {facts.join(" · ")}
          </p>
          {row.snippet && (
            <p className="line-clamp-2 text-[11px] italic text-muted-foreground">
              {row.snippet}
            </p>
          )}
        </div>
        {canOpen && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-label={open ? "Hide text" : "Show text"}
            className="shrink-0 text-muted-foreground hover:text-foreground"
          >
            <ChevronDown
              size={14}
              className={cn("transition-transform", open && "rotate-180")}
            />
          </button>
        )}
      </div>
      {open && row.fileId && (
        <EvidenceText
          fileId={row.fileId}
          entityIds={entityIds}
          focusOffset={row.focusOffset ?? undefined}
        />
      )}
    </li>
  );
}

function EvidenceText({
  fileId,
  entityIds,
  focusOffset,
}: {
  fileId: string;
  entityIds: string[];
  focusOffset?: number;
}) {
  const { data: file } = useFile(fileId);
  if (!file) {
    return (
      <Loader2
        size={12}
        className="mx-2.5 mb-2 animate-spin text-muted-foreground"
      />
    );
  }
  return (
    <div className="max-h-80 overflow-auto border-t border-border bg-background">
      <EntityMentionText
        fileId={fileId}
        datasetId={file.datasetId}
        entityIds={entityIds}
        focusOffset={focusOffset}
      />
    </div>
  );
}
