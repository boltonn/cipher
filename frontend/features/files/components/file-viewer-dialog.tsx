"use client";

import { CopyableId } from "@/components/copyable-id";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Separator } from "@/components/ui/separator";
import type { FacePublic } from "@/features/faces/types";
import { cn } from "@/lib/utils";
import { ChevronLeft, ChevronRight, ExternalLink, Loader2 } from "lucide-react";
import Link from "next/link";
import type { FileBrowserItem, FileLocationTarget } from "../types";
import { FileWorkspace } from "./file-workspace";

interface FileViewerDialogProps {
  file: FileBrowserItem | null;
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  /** Prev/next navigation across a file list -- omit for single-file contexts (e.g. opening a chat citation). */
  onNext?: () => void;
  onPrev?: () => void;
  hasNext?: boolean;
  hasPrev?: boolean;
  /** Where to jump on open -- e.g. a search result's chunk or a chat citation. */
  locationTarget?: FileLocationTarget;
  /** Face to pre-select when the file is an analysed image. */
  focusFaceId?: string;
  /** Emblem to show selected when the file is an image. */
  focusEmblemId?: string;
  /** Run a "find similar faces" search; defaults to navigating to /faces?similar=<id>. */
  onFindSimilarFace?: (faceId: string) => void;
  onCreatePersonFromFace?: (face: FacePublic) => void;
}

export function FileViewerDialog({
  file,
  isOpen,
  onOpenChange,
  onNext,
  onPrev,
  hasNext = false,
  hasPrev = false,
  locationTarget,
  focusFaceId,
  focusEmblemId,
  onFindSimilarFace,
  onCreatePersonFromFace,
}: FileViewerDialogProps) {
  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent
        className="flex h-[92vh] w-full max-w-[95vw] flex-col gap-0 overflow-hidden border-border bg-card p-0 shadow-2xl ring-1 ring-foreground/5 md:max-w-[90vw] lg:max-w-[85vw]"
        aria-describedby={undefined}
      >
        {!file?.id ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-4">
            <Loader2 className="h-8 w-8 animate-spin text-primary" />
            <DialogTitle className="text-[11px]">Loading…</DialogTitle>
          </div>
        ) : (
          <FileWorkspace
            key={file.id}
            file={{ ...file, id: file.id }}
            locationTarget={locationTarget}
            focusFaceId={focusFaceId}
            focusEmblemId={focusEmblemId}
            onFindSimilarFace={onFindSimilarFace}
            onCreatePersonFromFace={onCreatePersonFromFace}
            panelHeader={<PanelHeader file={{ ...file, id: file.id }} />}
            viewerOverlay={
              (onPrev || onNext) && <StepArrows onPrev={onPrev} onNext={onNext} hasPrev={hasPrev} hasNext={hasNext} />
            }
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

/** The dialog's title, file type, id and the way out to the file page. */
function PanelHeader({ file }: { file: FileBrowserItem & { id: string } }) {
  return (
    <>
      <DialogHeader className="shrink-0 p-5 pr-12 pb-4">
        <div className="mb-1 flex items-center justify-between">
          <DialogTitle className="truncate text-[11px] normal-case">{file.filename}</DialogTitle>
          <span className="ml-2 shrink-0 rounded border border-primary/20 bg-primary/10 px-2 py-0.5 font-mono text-[11px] text-primary">
            {file.filetype.toUpperCase()}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <CopyableId id={file.id} />
          <Link
            href={file.filetypeGroup === "table" ? `/tables/${file.sha256}` : `/files/${file.id}`}
            className="inline-flex shrink-0 items-center gap-1 text-xs text-primary hover:underline"
          >
            {file.filetypeGroup === "table" ? "Open table" : "Open file page"} <ExternalLink size={10} />
          </Link>
        </div>
      </DialogHeader>
      <Separator className="bg-foreground/5" />
    </>
  );
}

/** Previous / next over the viewer, shown on hover, for dialogs opened on a list of files. */
function StepArrows({
  onPrev,
  onNext,
  hasPrev,
  hasNext,
}: {
  onPrev?: () => void;
  onNext?: () => void;
  hasPrev: boolean;
  hasNext: boolean;
}) {
  const arrow = cn(
    "pointer-events-auto h-14 w-14 rounded-full border border-border bg-black/40 text-white opacity-0 transition-all group-hover/viewer:opacity-100 disabled:opacity-0",
    "hover:border-primary/50 hover:bg-primary/20 hover:text-primary"
  );
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-between px-4">
      <Button
        variant="ghost"
        size="icon"
        onClick={onPrev}
        disabled={!hasPrev}
        className={arrow}
        aria-label="Previous file"
      >
        <ChevronLeft className="h-8 w-8" strokeWidth={1.5} />
      </Button>
      <Button variant="ghost" size="icon" onClick={onNext} disabled={!hasNext} className={arrow} aria-label="Next file">
        <ChevronRight className="h-8 w-8" strokeWidth={1.5} />
      </Button>
    </div>
  );
}
