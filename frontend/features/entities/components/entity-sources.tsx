"use client";

import { RestrictedEvidenceNote } from "@/features/entities/components/restricted-evidence";
import { Pagination } from "@/components/pagination";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Section } from "@/features/entities/components/section";
import { useEntitySources } from "@/features/entities/hooks/use-entities";
import type { EntitySourceFile } from "@/features/entities/types";
import { cn, humanize } from "@/lib/utils";
import { FileText, Loader2, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

export const SOURCES_PAGE_SIZE = 5;

/** What found the evidence, in analyst words; `isModel` marks AI/ML output (annotation color). */
const EXTRACTOR_LABELS: Record<string, { label: string; isModel?: boolean }> = {
  nerd: { label: "Named in text", isModel: true },
  gliner: { label: "Named in text", isModel: true },
  llm: { label: "LLM reading", isModel: true },
  membership: { label: "LLM reading", isModel: true },
  alpr: { label: "License plate", isModel: true },
  selectors: { label: "Pattern in text" },
  email_headers: { label: "Email header" },
  signature: { label: "Email signature" },
  iddoc: { label: "ID document" },
  contacts: { label: "Contact card" },
  tabular: { label: "Table" },
  ics: { label: "Calendar invite" },
  manual: { label: "Marked by analyst" },
};

export function extractorLabel(extractor: string) {
  return EXTRACTOR_LABELS[extractor] ?? { label: humanize(extractor) };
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

/** The dossier "Sources" section; `textSearchHref` adds a text-search link when the entity is named in text. */
export function EntitySourcesSection({
  entityId,
  from,
  textSearchHref,
}: {
  entityId: string;
  from: string;
  textSearchHref?: string | null;
}) {
  return (
    <Section
      id="sources"
      title="Sources"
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
      <EntitySources entityId={entityId} from={from} />
      <RestrictedEvidenceNote entityId={entityId} kind="mention" className="mt-3" />
    </Section>
  );
}

/** Every file holding evidence for an entity -- NER, patterns, email headers, ID documents, plates, ... */
export function EntitySources({ entityId, from }: { entityId: string; from: string }) {
  const [page, setPage] = useState(1);
  const { data, isPending, isFetching } = useEntitySources(entityId, page, SOURCES_PAGE_SIZE);

  if (isPending) {
    return (
      <div className="flex items-center gap-2 py-4 text-xs text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading sources…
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
            ...new Map(source.extractors.map((e) => [extractorLabel(e).label, extractorLabel(e)])).values(),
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
                  {labels.map(({ label, isModel }) => (
                    <Badge
                      key={label}
                      variant="outline"
                      className={cn(
                        "h-5 px-1.5 text-[11px] font-normal",
                        isModel ? "border-annotation/40 text-annotation" : "border-border text-muted-foreground"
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
