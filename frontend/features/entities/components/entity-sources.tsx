"use client";

import { RestrictedEvidenceNote } from "@/features/entities/components/restricted-evidence";
import { Pagination } from "@/components/pagination";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Section } from "@/features/entities/components/section";
import { useEntitySources } from "@/features/entities/hooks/use-entities";
import { useOntology } from "@/features/entities/hooks/use-entities";
import type { EntitySourceFile, MentionSource } from "@/features/entities/types";
import { cn, humanize } from "@/lib/utils";
import { FileText, Search } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import Link from "next/link";
import { useState } from "react";

export const SOURCES_PAGE_SIZE = 5;

/** Each mention source's label and flags, from the ontology, looked up by source. */
export function useMentionSources() {
  const { data: ontology } = useOntology();
  const bySource = new Map((ontology?.mentionSources ?? []).map((item) => [item.source, item]));
  return (source: MentionSource) => bySource.get(source);
}

/** The file opened where the evidence is: its text at the first span, otherwise the file itself. */
export function entitySourceHref(source: Pick<EntitySourceFile, "fileId" | "focusOffset">, from: string) {
  const params = new URLSearchParams({ from });
  if (source.focusOffset != null) params.set("focus", String(source.focusOffset));
  return `/files/${source.fileId}?${params}`;
}

/** How many files hold evidence for an entity (shares the first page's query with the Sources list). */
export function useEntitySourceTotal(entityId: string) {
  return useEntitySources(entityId, 1, SOURCES_PAGE_SIZE).data?.total;
}

/** The dossier "Mentions" section (one row per file holding them); `textSearchHref` adds a text-search link when the entity is named in text. */
export function EntitySourcesSection({
  entityId,
  from,
  textSearchHref,
}: {
  entityId: string;
  from: string;
  textSearchHref?: string | null;
}) {
  const total = useEntitySourceTotal(entityId);
  return (
    <Section
      id="sources"
      title={total ? `Mentions · in ${total.toLocaleString()} file${total === 1 ? "" : "s"}` : "Mentions"}
      emptyText={total === 0 ? "None in your datasets yet." : undefined}
      icon={<FileText size={14} className="text-primary" />}
      action={
        textSearchHref && (
          <Button asChild variant="ghost" size="sm" className="h-7 gap-1.5 text-xs font-medium text-primary">
            <Link href={textSearchHref}>
              <Search size={13} /> Search text
            </Link>
          </Button>
        )
      }
    >
      {total !== 0 && <EntitySources entityId={entityId} from={from} />}
      <RestrictedEvidenceNote entityId={entityId} kind="mention" className={total === 0 ? "mt-2" : "mt-3"} />
    </Section>
  );
}

/** Every file holding evidence for an entity -- NER, patterns, email headers, ID documents, plates, ... */
export function EntitySources({ entityId, from }: { entityId: string; from: string }) {
  const [page, setPage] = useState(1);
  const { data, isPending, isFetching } = useEntitySources(entityId, page, SOURCES_PAGE_SIZE);
  const mentionSource = useMentionSources();

  if (isPending) {
    return (
      <div className="divide-y divide-border/60 rounded-lg border border-border">
        {Array.from({ length: SOURCES_PAGE_SIZE }, (_, i) => (
          <div key={i} className="flex items-center gap-3 px-3 py-2">
            <Skeleton className="h-3 flex-1" />
            <Skeleton className="h-3 w-16" />
            <Skeleton className="h-3 w-14" />
          </div>
        ))}
      </div>
    );
  }
  if (!data?.total) {
    return <p className="text-xs italic text-muted-foreground">No files in your datasets hold evidence for this.</p>;
  }

  return (
    <div className="space-y-2">
      <ul className="divide-y divide-border/60 rounded-lg border border-border">
        {data.data.map((source) => {
          const labels = [
            ...new Map(
              source.sources.flatMap((item) => {
                const found = mentionSource(item);
                return found ? [[found.label, found] as const] : [];
              })
            ).values(),
          ];
          return (
            <li key={source.fileId}>
              <Link
                href={entitySourceHref(source, from)}
                className="flex items-center gap-3 px-3 py-1.5 text-xs transition-colors hover:bg-primary/5"
              >
                <span className="min-w-0 flex-1 truncate">
                  <span className="font-medium text-foreground">{source.title || source.filename}</span>
                  {source.title && <span className="ml-2 text-muted-foreground">{source.filename}</span>}
                </span>
                <span className="flex shrink-0 gap-1">
                  {labels.map(({ label, isModelOutput }) => (
                    <Badge
                      key={label}
                      variant="outline"
                      className={cn(
                        "h-5 px-1.5 text-[11px] font-normal",
                        isModelOutput ? "border-annotation/40 text-annotation" : "border-border text-muted-foreground"
                      )}
                    >
                      {label}
                    </Badge>
                  ))}
                </span>
                <span className="w-24 shrink-0 text-right text-[11px] tabular-nums text-muted-foreground">
                  {source.dateContent
                    ? new Date(source.dateContent).toLocaleDateString()
                    : humanize(source.filetypeGroup)}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
      {data.total > SOURCES_PAGE_SIZE && (
        <Pagination
          variant="compact"
          showRange
          currentPage={page}
          totalItems={data.total}
          itemsPerPage={SOURCES_PAGE_SIZE}
          isLoading={isFetching}
          onPageChange={setPage}
        />
      )}
    </div>
  );
}
