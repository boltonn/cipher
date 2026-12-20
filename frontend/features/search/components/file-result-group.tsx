"use client";

import { cn } from "@/lib/utils";
import { format } from "date-fns";
import { Database, Languages, Target, Sparkles } from "lucide-react";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { matchTerms, snippetRange, withoutTableMarkup } from "../highlight";
import type { GroupedFileResult, SearchMode } from "../types";
import { MentionMarkedText } from "./mention-marked-text";
import { SOURCE_ORIGIN, sourceLabel } from "./source-filter";
import { textOffsets } from "@/lib/text-offsets";
import type { ChunkTranslation } from "@/features/translation/types";
import { languageName } from "@/lib/languages";
import { TagChips } from "@/features/tags/components/tag-chips";

interface FileResultGroupProps {
  group: GroupedFileResult;
  isSelected: boolean;
  onSelect: (chunkId: string) => void;
  searchMode: SearchMode;
  query: string | null;
  /** English for the top hit, when the results are shown in English and some of it isn't English. */
  translation?: ChunkTranslation & { translatedFrom: string | null };
}

/** One row per file: its best-matching snippet, plus (semantic/hybrid only) a
 * match count -- step through the rest from the preview pane's match
 * navigator. BM25 text search (and browsing) skips the count: every chunk
 * of a file that mentions the term "matches" in some literal sense, so the
 * number doesn't carry the same signal a fuzzy semantic/hybrid match count does. */
const FILETYPE_GROUP_LABELS = { document: "Document", email: "Email", image: "Image" } as const;

/** "2 copies · 2 datasets" when the same text is held by more than one file you can see. */
function copiesLabel(copyCount: number, datasetCount: number): string | null {
  if (copyCount <= 1) return null;
  const copies = `${copyCount} copies`;
  return datasetCount > 1 ? `${copies} · ${datasetCount} datasets` : copies;
}

export function FileResultGroup({ group, isSelected, onSelect, searchMode, query, translation }: FileResultGroupProps) {
  const topChunk = group.chunks.find((c) => c.id === group.topChunkId) ?? group.chunks[0];
  const showMatchSignals = searchMode === "semantic" || searchMode === "hybrid";

  const dateLabel = (() => {
    const raw = topChunk.dateContent;
    if (!raw) return null;
    const d = new Date(raw);
    return Number.isNaN(d.getTime()) ? null : format(d, "d MMM yyyy");
  })();
  const meta = [
    FILETYPE_GROUP_LABELS[group.filetypeGroup],
    topChunk.sender,
    topChunk.pageNumber ? `p. ${topChunk.pageNumber}` : null,
    dateLabel,
    copiesLabel(group.copyCount, group.datasetCount),
  ].filter(Boolean);
  const terms = matchTerms(topChunk, query, searchMode);
  // Translated text has no mention offsets; query terms are still marked (an English query finds English words).
  const text = withoutTableMarkup(translation?.textTranslated ?? topChunk.text);
  const spans = translation ? [] : topChunk.mentionSpans;
  const snippet = snippetRange(
    text,
    terms,
    spans.length ? textOffsets(text).toUtf16(spans[0].startOffset - topChunk.startOffset) : undefined
  );
  const isForeign = !!topChunk.language && topChunk.language !== "en";

  return (
    <button
      type="button"
      onClick={() => onSelect(group.topChunkId)}
      className={cn(
        "group relative block w-full cursor-pointer border-b border-border/50 p-4 text-left transition-all",
        isSelected
          ? "border-l-4 border-l-primary bg-primary/10 shadow-[inset_0_0_20px_color-mix(in_oklab,var(--primary)_6%,transparent)]"
          : "border-l-4 border-l-transparent hover:bg-muted/30"
      )}
    >
      <div className="flex items-center gap-2">
        <FiletypeGroupIcon filetypeGroup={group.filetypeGroup} className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="flex-1 truncate text-sm font-medium text-foreground">{group.displayName}</span>
        {showMatchSignals && group.matchCount > 1 && (
          <span className="shrink-0 text-xs text-muted-foreground">{group.matchCount} matches</span>
        )}
      </div>
      <div className="mb-1.5 mt-0.5 truncate text-xs text-muted-foreground">{meta.join(" · ")}</div>
      <p
        className={cn(
          "mb-2 line-clamp-3 text-sm",
          // Semantic: no words to mark, so a left rule in the app's indigo mirrors the preview pane's chunk wash.
          searchMode === "semantic" && "border-l-2 border-primary/30 pl-2.5",
          isSelected ? "text-foreground" : "text-muted-foreground"
        )}
      >
        {snippet.start > 0 && "…"}
        <MentionMarkedText
          text={text.slice(snippet.start, snippet.end)}
          offset={topChunk.startOffset + snippet.start}
          spans={spans}
          terms={terms}
        />
        {snippet.end < text.length && "…"}
      </p>
      <div className="flex flex-wrap items-center gap-1.5">
        {translation ? (
          <span
            className="inline-flex items-center gap-1 text-[11px] font-bold uppercase text-annotation"
            title={`Machine translation${translation.translatedFrom ? ` from ${languageName(translation.translatedFrom)}` : ""}`}
          >
            <Languages className="h-3 w-3" />
            {translation.translatedFrom}
          </span>
        ) : (
          isForeign && (
            <span className="rounded border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground">
              {languageName(topChunk.language!)}
            </span>
          )
        )}
        {topChunk.isSummary && (
          <span className="flex items-center gap-1 rounded border border-annotation/20 bg-annotation/10 px-1.5 py-0.5 text-[11px] font-bold text-annotation">
            <Sparkles className="h-2.5 w-2.5" /> AI summary
          </span>
        )}
        {/* a hybrid score is a rank blend, not a likeness, so a percentage of it means nothing */}
        {searchMode === "semantic" && (
          <div className="flex items-center gap-1 rounded border border-annotation/20 bg-annotation/10 px-1.5 py-0.5 text-[11px] font-bold text-annotation">
            <Target className="h-2.5 w-2.5" />
            {(topChunk.score * 100).toFixed(1)}%
          </div>
        )}
        <TagChips tags={group.tags} targetType="content" className="contents" />
        {[...group.messageStates, ...group.sourceTags].map((value) => (
          <span
            key={value}
            title={SOURCE_ORIGIN}
            className="flex items-center gap-1 rounded border border-border bg-secondary px-1.5 py-0.5 text-[11px] text-secondary-foreground"
          >
            <Database className="h-2.5 w-2.5 opacity-60" />
            {sourceLabel(value)}
          </span>
        ))}
      </div>
    </button>
  );
}
