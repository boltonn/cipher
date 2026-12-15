"use client";

import { Pagination } from "@/components/pagination";
import type { PaginationModeType } from "@/types/common";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { useChunkTranslations } from "@/features/translation/api";
import { languageName } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { Languages, Loader2 } from "lucide-react";
import type { GroupedFileResult, SearchMode, SearchSelection } from "../types";
import { FileResultGroup } from "./file-result-group";

interface ResultsListProps {
  groupedResults: GroupedFileResult[];
  selection: SearchSelection | null;
  onSelectChunk: (fileId: string, chunkId: string) => void;
  searchMode: SearchMode;
  query: string | null;
  /** False when semantic/hybrid mode has no typed query yet -- there's no match_all fallback for kNN. */
  canSearch: boolean;
  isPending: boolean;
  paginationMode: PaginationModeType;
  hasMore: boolean;
  isFetching: boolean;
  onLoadMore: () => void;
  currentPage: number;
  total: number;
  /** False for semantic / hybrid -- `total` then only sizes pagination, so no "of N" label. */
  totalIsExact: boolean;
  limit: number;
  onPageChange: (page: number) => void;
}

export function ResultsList({
  groupedResults,
  selection,
  onSelectChunk,
  searchMode,
  query,
  canSearch,
  isPending,
  paginationMode,
  hasMore,
  isFetching,
  onLoadMore,
  currentPage,
  total,
  totalIsExact,
  limit,
  onPageChange,
}: ResultsListProps) {
  const [showEnglish, setShowEnglish] = useLocalStorageState<boolean>("cipher:search:show-english", false);
  const topChunks = groupedResults.map(
    (group) => group.chunks.find((c) => c.id === group.topChunkId) ?? group.chunks[0]
  );
  // Every hit is sent: an English hit can hold a paragraph in another language (a French notice in an English email).
  const translations = useChunkTranslations(
    topChunks.map((chunk) => chunk.id),
    showEnglish
  );
  const foreignLanguages = topChunks.flatMap((chunk) => {
    const from = translations.data?.get(chunk.id)?.translatedFrom;
    if (showEnglish && translations.data?.has(chunk.id)) return [from ?? null];
    return chunk.language && chunk.language !== "en" ? [chunk.language] : [];
  });

  if (isPending) {
    return (
      <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Searching...
      </div>
    );
  }

  if (!canSearch) {
    return <p className="p-6 text-center text-xs italic text-muted-foreground">Type a query to search.</p>;
  }

  if (groupedResults.length === 0) {
    return <p className="p-6 text-center text-xs italic text-muted-foreground">No matches found.</p>;
  }

  return (
    <div>
      {foreignLanguages.length > 0 && (
        <div className="flex items-center gap-2 border-b border-border/50 px-4 py-2 text-xs text-muted-foreground">
          <Languages className="h-3.5 w-3.5 text-annotation" />
          <span className="flex-1 truncate">
            {foreignLanguages.length} of {groupedResults.length} in{" "}
            {[...new Set(foreignLanguages.map((code) => (code ? languageName(code) : "other languages")))].join(", ")}
          </span>
          {translations.isFetching && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          <div className="flex rounded-md border border-border p-0.5">
            {([false, true] as const).map((english) => (
              <button
                key={String(english)}
                type="button"
                onClick={() => setShowEnglish(english)}
                className={cn(
                  "h-6 rounded px-2 font-medium transition-colors",
                  showEnglish === english ? "bg-secondary text-secondary-foreground" : "hover:text-foreground"
                )}
              >
                {english ? "English" : "Original"}
              </button>
            ))}
          </div>
        </div>
      )}
      {groupedResults.map((group) => (
        <FileResultGroup
          key={group.fileId}
          group={group}
          isSelected={selection?.fileId === group.fileId}
          onSelect={(chunkId) => onSelectChunk(group.fileId, chunkId)}
          searchMode={searchMode}
          query={query}
          translation={showEnglish ? translations.data?.get(group.topChunkId) : undefined}
        />
      ))}

      {paginationMode === "normal" ? (
        <Pagination
          currentPage={currentPage}
          totalItems={total}
          itemsPerPage={limit}
          onPageChange={onPageChange}
          isLoading={isFetching}
          variant="compact"
          showRange={totalIsExact}
          className="px-2"
        />
      ) : (
        hasMore && (
          <button
            type="button"
            disabled={isFetching}
            onClick={onLoadMore}
            className="flex w-full items-center justify-center gap-2 border-t border-border/50 py-3 text-xs italic text-muted-foreground transition-colors hover:bg-foreground/[0.03] hover:text-primary disabled:opacity-50"
          >
            {isFetching ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : totalIsExact ? (
              `Load more (${groupedResults.length.toLocaleString()} of ${total.toLocaleString()})`
            ) : (
              "Load more"
            )}
          </button>
        )
      )}
    </div>
  );
}
