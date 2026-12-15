"use client";

import { CopyableId } from "@/components/copyable-id";
import { useElementWidth, useInlineThumbnailSidebar } from "@/components/viewers/document-viewer-sidebar";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { EntityMentionText } from "@/features/entities/components/entity-mention-text";
import { filesService, useFile, useCorrectBlockBox, useFileText } from "@/features/files/api";
import { PageBlockDialog } from "@/features/files/components/page-blocks";
import { FileSidePanel } from "@/features/files/components/file-side-panel";
import { FileViewerContent, useFileViewerData } from "@/features/files/components/file-viewer-content";
import type { FileBrowserItem, PageBlock } from "@/features/files/types";
import { cn } from "@/lib/utils";
import { useChunkTranslations } from "@/features/translation/api";
import { TranslatedFilePreview } from "@/features/translation/components/translated-file-preview";
import { TranslatedFileText } from "@/features/translation/components/translated-file-text";
import {
  AlignLeft,
  ChevronLeft,
  ChevronRight,
  Eye,
  FileText,
  Info,
  Languages,
  Loader2,
  Maximize2,
  Minimize2,
  MousePointerClick,
  ScanText,
  Waypoints,
} from "lucide-react";
import { useState } from "react";
import { matchTerms } from "../highlight";
import type { SearchChunk, SearchMode } from "../types";
import { ChunkHighlightedText } from "./chunk-highlighted-text";

interface PreviewPaneProps {
  fileId: string | null;
  chunk?: SearchChunk;
  query: string | null;
  /** Drives what gets highlighted: `text` marks matched words, `semantic` marks the chunk region, `hybrid` does both. */
  searchMode: SearchMode;
  /** Every match for the current file, in reading order -- powers the match navigator when there's more than one. */
  matches?: SearchChunk[];
  onSelectChunk?: (chunkId: string) => void;
  /** Whether the pane currently has the full width (results list hidden). */
  isExpanded?: boolean;
  onToggleExpand?: () => void;
  /** Entity filter in effect -- opens on the annotated extracted text, showing only these entities' mentions. */
  focusEntityIds?: string[];
  /** Mention-value filter in effect -- same, showing only mentions of these values. */
  focusMentionValues?: string[];
}

type FileViewMode = "preview" | "text";

/**
 * Two switches, each answering one question: Preview (the file as it looks) or Text (its words, with
 * search marks and entities), and -- for a hit not in English -- Original or English. Preview + English
 * is the file itself in English (an email as sent, a PDF / Office file / image with its text replaced in
 * place). Both choices are remembered across results and sessions (`useLocalStorageState`); the language
 * one is shared with the results list's Original / English switch. What gets highlighted follows the search mode: a `text` query marks
 * its matched words/phrases (ES highlights, or the raw query) in both the
 * rendered PDF and the text view; a `semantic` query instead block-highlights
 * the selected chunk's whole region in the text view and marks no words --
 * the natural-language query isn't a literal string worth marking; `hybrid`
 * does both. The text view's chunk-region highlight can still be toggled off.
 * A Details toggle swaps the content for the file page's side panel (summary, events, metadata, tags, comments).
 */
export function PreviewPane({
  fileId,
  chunk,
  query,
  searchMode,
  matches,
  onSelectChunk,
  isExpanded,
  onToggleExpand,
  focusEntityIds,
  focusMentionValues,
}: PreviewPaneProps) {
  const isFocused = !!focusEntityIds?.length || !!focusMentionValues?.length;
  const [storedViewMode, setFileViewMode] = useLocalStorageState<FileViewMode>("cipher:search:view", "preview");
  const [storedShowEntities, setShowEntities] = useLocalStorageState<boolean>("cipher:search:show-entities", false);
  // An entity filter means "review these mentions": start on the annotated text until the user picks a view.
  const [viewOverride, setViewOverride] = useState<FileViewMode | null>(isFocused ? "text" : null);
  const [entitiesOverride, setEntitiesOverride] = useState<boolean | null>(isFocused ? true : null);
  const [showEnglish, setShowEnglish] = useLocalStorageState<boolean>("cipher:search:show-english", false);
  const isLabelledForeign = !!chunk?.language && chunk.language !== "en";
  // An English hit can hold a paragraph in another language; with results in English, ask (cached server-side).
  const mixed = useChunkTranslations(chunk ? [chunk.id] : [], showEnglish && !isLabelledForeign);
  const isForeign = isLabelledForeign || (!!chunk && !!mixed.data?.has(chunk.id));
  const fileViewMode = viewOverride ?? storedViewMode;
  // English is offered (and remembered) only for hits that aren't in English.
  const inEnglish = showEnglish && isForeign;
  const showEntities = entitiesOverride ?? storedShowEntities;
  const [highlightChunk, setHighlightChunk] = useState(searchMode !== "text");
  const [showMetadata, setShowMetadata] = useState(false);
  const { data: file, isPending } = useFile(fileId ?? undefined);
  const { data: fileText } = useFileText(fileId ?? undefined);
  const [showBlocks, setShowBlocks] = useLocalStorageState<boolean>("cipher:search:show-text-regions", false);
  const [selectedBlock, setSelectedBlock] = useState<PageBlock | null>(null);
  const [adjustingBlock, setAdjustingBlock] = useState<PageBlock | null>(null);
  const correctBlockBox = useCorrectBlockBox(fileId ?? "");
  const blocks = fileText?.layout ?? [];
  const [viewerRef, viewerWidth] = useElementWidth<HTMLDivElement>();
  const sidebarFitsInline = useInlineThumbnailSidebar(viewerWidth);
  const fileUrl = file?.id ? filesService.getFileUrl(file.id) : undefined;
  const browserItem: FileBrowserItem | null = file ? { ...file, type: "file" } : null;
  const { textContent, isTextLoading, email, isEmailLoading, table, isTableLoading } = useFileViewerData(
    browserItem,
    fileUrl
  );

  if (!fileId) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 px-6 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-muted/60 text-muted-foreground">
          <FileText className="h-5 w-5" />
        </div>
        <div>
          <p className="text-sm font-medium text-foreground">Nothing selected</p>
          <p className="mt-1 text-xs text-muted-foreground">Pick a result on the left to read it here.</p>
        </div>
        <ul className="space-y-1.5 text-left text-[11px] text-muted-foreground">
          <li className="flex items-center gap-2">
            <MousePointerClick className="h-3 w-3 shrink-0 text-primary/60" />
            The matched passage opens highlighted in context.
          </li>
          <li className="flex items-center gap-2">
            <Eye className="h-3 w-3 shrink-0 text-primary/60" />
            Switch between the file as it looks and its text.
          </li>
          <li className="flex items-center gap-2">
            <Info className="h-3 w-3 shrink-0 text-primary/60" />
            “Details” shows the file’s summary, events, metadata, tags and comments.
          </li>
        </ul>
      </div>
    );
  }

  if (isPending || !browserItem) {
    return (
      <div className="flex h-full items-center justify-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading file...
      </div>
    );
  }

  const terms = matchTerms(chunk, query, searchMode);
  const matchIndex = chunk && matches ? matches.findIndex((m) => m.id === chunk.id) : -1;
  const hasMultipleMatches = matchIndex >= 0 && (matches?.length ?? 0) > 1;
  const stepMatch = (delta: number) => {
    if (!matches || matchIndex < 0 || !onSelectChunk) return;
    const next = matches[(matchIndex + delta + matches.length) % matches.length];
    onSelectChunk(next.id);
  };

  const barActions = (
    <>
      <button
        type="button"
        onClick={() => setShowMetadata((current) => !current)}
        className={cn(
          "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
          showMetadata ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
        )}
      >
        <Info className="h-3.5 w-3.5 shrink-0" />
        Details
      </button>
      {onToggleExpand && (
        <button
          type="button"
          onClick={onToggleExpand}
          title={isExpanded ? "Show results list" : "Expand preview"}
          className="flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:text-foreground"
        >
          {isExpanded ? <Minimize2 className="h-3.5 w-3.5 shrink-0" /> : <Maximize2 className="h-3.5 w-3.5 shrink-0" />}
        </button>
      )}
    </>
  );

  const switchClass = (isActive: boolean) =>
    cn(
      "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
      isActive ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
    );
  const isOriginalText = fileViewMode === "text" && !inEnglish && !showMetadata;

  // Both switches stay available whether or not a chunk is selected -- a selected chunk only changes
  // what the text view highlights, it shouldn't lock the user out of the file itself.
  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center gap-0.5 border-b border-border px-4 py-2">
        {(
          [
            { mode: "preview", label: "Preview", Icon: Eye },
            { mode: "text", label: "Text", Icon: AlignLeft },
          ] as const
        ).map(({ mode, label, Icon }) => (
          <button
            key={mode}
            type="button"
            onClick={() => {
              setFileViewMode(mode);
              setViewOverride(null);
              setShowMetadata(false);
            }}
            data-selected-chip={(fileViewMode === mode && !showMetadata) || undefined}
            className={switchClass(fileViewMode === mode && !showMetadata)}
          >
            <Icon className="h-3.5 w-3.5 shrink-0" />
            {label}
          </button>
        ))}
        {isForeign && !showMetadata && (
          <div className="ml-3 flex items-center gap-0.5 border-l border-border pl-3">
            {([false, true] as const).map((english) => (
              <button
                key={String(english)}
                type="button"
                onClick={() => setShowEnglish(english)}
                data-selected-chip={showEnglish === english || undefined}
                className={switchClass(showEnglish === english)}
              >
                {english && <Languages className="h-3.5 w-3.5 shrink-0" />}
                {english ? "English" : "Original"}
              </button>
            ))}
          </div>
        )}
        {fileViewMode === "preview" && !inEnglish && !showMetadata && blocks.length > 0 && (
          <div className="ml-3 flex items-center gap-1 border-l border-border pl-3">
            <button
              type="button"
              onClick={() => setShowBlocks(!showBlocks)}
              title="Outline the blocks of text OCR read; click one to see or correct it"
              className={cn(
                "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
                showBlocks ? "bg-annotation/15 text-annotation" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <ScanText className="h-3.5 w-3.5 shrink-0" />
              Text regions
            </button>
          </div>
        )}
        {chunk && isOriginalText && !showEntities && (
          <div className="ml-3 flex items-center gap-2 border-l border-border pl-3">
            <Switch id="highlight-chunk" checked={highlightChunk} onCheckedChange={setHighlightChunk} />
            <Label htmlFor="highlight-chunk" className="text-xs text-muted-foreground">
              Highlight chunk
            </Label>
          </div>
        )}
        {isOriginalText && file?.datasetId && (
          <div className="ml-3 flex items-center gap-1 border-l border-border pl-3">
            <button
              type="button"
              onClick={() => {
                setShowEntities(!showEntities);
                setEntitiesOverride(null);
              }}
              className={cn(
                "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
                showEntities ? "bg-annotation/15 text-annotation" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Waypoints className="h-3.5 w-3.5 shrink-0" />
              {isFocused ? "Mentions" : "Entities"}
            </button>
          </div>
        )}
        {hasMultipleMatches && isOriginalText && (
          <div className="ml-3 flex items-center gap-0.5 border-l border-border pl-3">
            <button
              type="button"
              onClick={() => stepMatch(-1)}
              title="Previous match"
              className="flex h-6 w-6 items-center justify-center rounded text-muted-foreground transition-colors hover:text-foreground"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="px-0.5 text-xs tabular-nums text-muted-foreground">
              Match {matchIndex + 1} of {matches?.length}
            </span>
            <button
              type="button"
              onClick={() => stepMatch(1)}
              title="Next match"
              className="flex h-6 w-6 items-center justify-center rounded text-muted-foreground transition-colors hover:text-foreground"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
        <div className="ml-auto flex items-center gap-1">{barActions}</div>
      </div>
      {showMetadata ? (
        <MetadataView file={browserItem} />
      ) : inEnglish && fileViewMode === "preview" ? (
        <div className="min-h-0 flex-1">
          <TranslatedFilePreview file={browserItem} hasEmailHtml={!!email?.html} focusOffset={chunk?.startOffset} />
        </div>
      ) : inEnglish ? (
        <div className="min-h-0 flex-1 overflow-auto">
          <TranslatedFileText fileId={fileId} filetype={file?.filetype} focusOffset={chunk?.startOffset} />
        </div>
      ) : fileViewMode === "text" ? (
        <div className="min-h-0 flex-1 overflow-auto">
          {showEntities && file?.datasetId ? (
            <EntityMentionText
              fileId={fileId}
              datasetId={file.datasetId}
              entityIds={focusEntityIds}
              mentionValues={focusMentionValues}
              focusOffset={chunk?.mentionSpans[0]?.startOffset ?? chunk?.startOffset}
            />
          ) : (
            <ChunkHighlightedText fileId={fileId} chunk={chunk} terms={terms} highlightChunk={highlightChunk} />
          )}
        </div>
      ) : (
        <div ref={viewerRef} className="relative flex min-h-0 flex-1 flex-col overflow-hidden bg-black">
          <FileViewerContent
            file={browserItem}
            fileUrl={fileUrl}
            textContent={textContent}
            isTextLoading={isTextLoading}
            email={email}
            isEmailLoading={isEmailLoading}
            table={table}
            isTableLoading={isTableLoading}
            sidebarFitsInline={sidebarFitsInline}
            searchQuery={searchMode === "semantic" ? undefined : (query ?? undefined)}
            pageBlocks={
              showBlocks && blocks.length
                ? {
                    blocks,
                    onSelect: setSelectedBlock,
                    editing: adjustingBlock
                      ? {
                          block: adjustingBlock,
                          isSaving: correctBlockBox.isPending,
                          onSave: (box) =>
                            correctBlockBox.mutate(
                              { index: blocks.indexOf(adjustingBlock), box },
                              { onSuccess: () => setAdjustingBlock(null) }
                            ),
                          onCancel: () => setAdjustingBlock(null),
                        }
                      : undefined,
                  }
                : undefined
            }
          />
        </div>
      )}
      {fileText && (
        <PageBlockDialog
          fileId={fileId}
          fileText={fileText.text}
          block={selectedBlock}
          onClose={() => setSelectedBlock(null)}
          onAdjustBox={(block) => {
            setSelectedBlock(null);
            setAdjustingBlock(block);
          }}
        />
      )}
    </div>
  );
}

function MetadataView({ file }: { file: FileBrowserItem }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-4">
      <div className="mx-auto max-w-2xl">
        <div className="mb-1 flex items-center justify-between gap-2">
          <span className="truncate text-[11px] font-semibold uppercase tracking-wide text-foreground">
            {file.filename}
          </span>
          <span className="shrink-0 rounded border border-primary/20 bg-primary/10 px-2 py-0.5 font-mono text-[11px] text-primary">
            {file.filetype.toUpperCase()}
          </span>
        </div>
        {file.id && (
          <div className="mb-4">
            <CopyableId id={file.id} />
          </div>
        )}
        <FileSidePanel file={file} showText={false} />
      </div>
    </div>
  );
}
