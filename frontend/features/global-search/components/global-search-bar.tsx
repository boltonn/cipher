"use client";

import { ExactMatchToggle } from "@/components/exact-match-toggle";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ATTACHMENT_ACCEPT } from "@/features/chat/lib/attachments";
import { FacePickerDialog } from "@/features/faces/components/face-picker";
import { FileText, Image as ImageIcon, Plus, ScanFace, Search, Sparkles } from "lucide-react";
import { useRef, useState } from "react";
import { useAskAi } from "../hooks/use-ask-ai";
import { usePhotoSearch } from "../hooks/use-photo-search";
import { PhotoSearchDialog } from "./photo-search-dialog";

interface GlobalSearchBarProps {
  query: string;
  datasetIds: string[];
  onSearch: (query: string) => void;
  onDraftChange?: (draft: string) => void;
  isSearching?: boolean;
  exactMatch: boolean;
  onExactMatchChange: (exactMatch: boolean) => void;
  /** The start page: a larger box, focused on load. */
  isStart?: boolean;
}

/**
 * One box for everything: commits on Enter only (blur would fire a search when clicking a result). "+" searches
 * by a photo or takes a file to Chat, as dropping or pasting one does; "Ask AI" asks Chat what is typed.
 */
export function GlobalSearchBar({
  query,
  datasetIds,
  onSearch,
  onDraftChange,
  isSearching,
  exactMatch,
  onExactMatchChange,
  isStart = false,
}: GlobalSearchBarProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const onPickedRef = useRef<(file: File) => void>(() => {});
  const [draft, setDraft] = useState(query);
  const [dropped, setDropped] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const askAi = useAskAi(datasetIds);
  const photos = usePhotoSearch(datasetIds);

  // The search on screen is not a question about the file; only words typed since are.
  const askAboutFile = (file: File) => askAi(draft === query ? "" : draft, [file]);
  const pickFile = (accept: string, onPicked: (file: File) => void) => {
    if (!fileInputRef.current) return;
    onPickedRef.current = onPicked;
    fileInputRef.current.accept = accept;
    fileInputRef.current.click();
  };
  const takeFile = (file: File | undefined) => {
    if (!file) return;
    if (file.type.startsWith("image/")) setDropped(file);
    else askAboutFile(file);
  };
  const withDropped = (action: (file: File) => void) => () => {
    if (dropped) action(dropped);
    setDropped(null);
  };

  return (
    <div
      onPaste={(event) => {
        if (!event.clipboardData.files.length) return;
        event.preventDefault();
        takeFile(event.clipboardData.files[0]);
      }}
    >
      <SearchBarShell
        size={isStart ? "lg" : "default"}
        isActive={isSearching || isDragging || photos.isDetecting}
        icon={<Search className="size-4 text-muted-foreground" />}
        leading={
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Search with a photo or file"
                title="Search with a photo or file"
                className="size-8 text-muted-foreground hover:text-foreground"
              >
                <Plus className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-64">
              <DropdownMenuItem onSelect={() => pickFile("image/*", photos.findImages)}>
                <ImageIcon /> Find similar images
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => pickFile("image/*", photos.findPerson)}>
                <ScanFace /> Find a person by their face
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => pickFile(ATTACHMENT_ACCEPT, askAboutFile)}>
                <FileText /> Ask AI about a file
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        }
        onDragOver={(event) => {
          event.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setIsDragging(false);
          takeFile(event.dataTransfer.files[0]);
        }}
      >
        <SearchInput
          value={query}
          onSearch={onSearch}
          onDraftChange={(next) => {
            setDraft(next);
            onDraftChange?.(next);
          }}
          searchOnBlur={false}
          historyKey={false}
          autoFocus={isStart}
          ariaLabel="Search everything"
          placeholder="Search people, emails, documents, images…"
        />
        <div className="flex shrink-0 items-center gap-3 pl-1">
          <ExactMatchToggle value={exactMatch} onChange={onExactMatchChange} />
          <button
            type="button"
            title="Ask the assistant instead: it reads the files and answers with its sources"
            onClick={() => askAi(draft)}
            className="-mr-1.5 flex h-7 items-center gap-1.5 rounded-md border border-annotation/30 bg-annotation/10 px-2.5 text-xs font-medium text-annotation transition-colors hover:bg-annotation/20"
          >
            <Sparkles className="size-3.5" /> Ask AI
          </button>
        </div>
      </SearchBarShell>
      <input
        ref={fileInputRef}
        type="file"
        aria-label="Photo or file to search with"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) onPickedRef.current(file);
        }}
      />
      {dropped && (
        <PhotoSearchDialog
          photo={dropped}
          onFindImages={withDropped(photos.findImages)}
          onFindPerson={withDropped(photos.findPerson)}
          onAskAi={withDropped(askAboutFile)}
          onClose={() => setDropped(null)}
        />
      )}
      {photos.pending && (
        <FacePickerDialog
          isOpen
          onOpenChange={(open) => !open && photos.clearPending()}
          file={photos.pending.photo}
          faces={photos.pending.faces}
          onConfirm={(index) => photos.pending && photos.findFace(photos.pending.photo, photos.pending.faces[index])}
        />
      )}
    </div>
  );
}
