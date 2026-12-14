"use client";

import { ImageLoading, useImageLoaded } from "@/components/image-loading";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { cn } from "@/lib/utils";
import { Check, Loader2, Move, Pencil } from "lucide-react";
import { useRef, useState } from "react";
import type { NormalizedBox, PageBlock } from "../types";
import { FileTextCorrection } from "./file-text-correction";

/** A block being moved or resized: the analyst's new box goes to `onSave`. */
export interface PageBlockEditing {
  block: PageBlock;
  isSaving: boolean;
  onSave: (box: NormalizedBox) => void;
  onCancel: () => void;
}

/** What a viewer needs to outline a file's OCR blocks (and edit one's box). */
export interface PageBlocksControl {
  blocks: PageBlock[];
  onSelect: (block: PageBlock) => void;
  editing?: PageBlockEditing;
}

/**
 * OCR text blocks outlined over a page (a PDF page or an image), placed by their 0-1 boxes inside a
 * parent the size of the page. OCR output is AI output, so the outlines use the annotation colour.
 */
export function PageBlocksLayer({ blocks, onSelect, editing }: PageBlocksControl) {
  return (
    <div data-page-blocks className="absolute inset-0 z-20">
      {blocks.map((block, index) =>
        block === editing?.block ? (
          <BoxEditor key={`${block.page}-${index}`} editing={editing} />
        ) : (
          <button
            key={`${block.page}-${index}`}
            type="button"
            title={block.text}
            disabled={!!editing}
            onClick={() => onSelect(block)}
            className={cn(
              "absolute rounded-[2px] border transition-colors hover:bg-annotation/15 disabled:pointer-events-none disabled:opacity-40",
              block.isCorrected ? "border-primary/70" : "border-annotation/70"
            )}
            style={boxStyle(block.box)}
          />
        )
      )}
    </div>
  );
}

function boxStyle(box: NormalizedBox) {
  return {
    left: `${box.xmin * 100}%`,
    top: `${box.ymin * 100}%`,
    width: `${(box.xmax - box.xmin) * 100}%`,
    height: `${(box.ymax - box.ymin) * 100}%`,
  };
}

type DragMode = "move" | "nw" | "ne" | "sw" | "se";
const CORNERS: { mode: DragMode; className: string }[] = [
  { mode: "nw", className: "-left-1.5 -top-1.5 cursor-nwse-resize" },
  { mode: "ne", className: "-right-1.5 -top-1.5 cursor-nesw-resize" },
  { mode: "sw", className: "-bottom-1.5 -left-1.5 cursor-nesw-resize" },
  { mode: "se", className: "-bottom-1.5 -right-1.5 cursor-nwse-resize" },
];
const MIN_SIDE = 0.01;
const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);

/** `start` moved (or one corner dragged) by `dx`, `dy` page fractions, kept on the page. */
function dragged(start: NormalizedBox, mode: DragMode, dx: number, dy: number): NormalizedBox {
  if (mode === "move") {
    const x = clamp(dx, -start.xmin, 1 - start.xmax);
    const y = clamp(dy, -start.ymin, 1 - start.ymax);
    return { xmin: start.xmin + x, xmax: start.xmax + x, ymin: start.ymin + y, ymax: start.ymax + y };
  }
  const box = { ...start };
  if (mode === "nw" || mode === "sw") box.xmin = clamp(start.xmin + dx, 0, start.xmax - MIN_SIDE);
  if (mode === "ne" || mode === "se") box.xmax = clamp(start.xmax + dx, start.xmin + MIN_SIDE, 1);
  if (mode === "nw" || mode === "ne") box.ymin = clamp(start.ymin + dy, 0, start.ymax - MIN_SIDE);
  if (mode === "sw" || mode === "se") box.ymax = clamp(start.ymax + dy, start.ymin + MIN_SIDE, 1);
  return box;
}

/** The block's box, dragged to move and by its corners to resize, with Save / Cancel under it. */
function BoxEditor({ editing }: { editing: PageBlockEditing }) {
  const [box, setBox] = useState(editing.block.box);
  const drag = useRef<{ mode: DragMode; x: number; y: number; start: NormalizedBox; page: DOMRect } | null>(null);

  const startDrag = (event: React.PointerEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();
    const page = event.currentTarget.closest("[data-page-blocks]")?.getBoundingClientRect();
    if (!page) return;
    const mode = (event.currentTarget.dataset.drag ?? "move") as DragMode;
    drag.current = { mode, x: event.clientX, y: event.clientY, start: box, page };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const moveDrag = (event: React.PointerEvent<HTMLElement>) => {
    const current = drag.current;
    if (!current) return;
    const dx = (event.clientX - current.x) / current.page.width;
    const dy = (event.clientY - current.y) / current.page.height;
    setBox(dragged(current.start, current.mode, dx, dy));
  };
  const endDrag = () => {
    drag.current = null;
  };
  const dragProps = { onPointerDown: startDrag, onPointerMove: moveDrag, onPointerUp: endDrag };

  return (
    <div
      className="absolute cursor-move touch-none rounded-[2px] border-2 border-primary bg-primary/10"
      style={boxStyle(box)}
      data-drag="move"
      {...dragProps}
    >
      {CORNERS.map(({ mode, className }) => (
        <span
          key={mode}
          data-drag={mode}
          className={cn("absolute h-3 w-3 touch-none rounded-sm border border-primary bg-background", className)}
          {...dragProps}
        />
      ))}
      <div
        className={cn(
          "absolute left-0 flex gap-1 whitespace-nowrap",
          box.ymax > 0.9 ? "bottom-full mb-2" : "top-full mt-2"
        )}
        onPointerDown={(event) => event.stopPropagation()}
      >
        <Button size="sm" className="h-7 text-xs" disabled={editing.isSaving} onClick={() => editing.onSave(box)}>
          {editing.isSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
          Save box
        </Button>
        <Button size="sm" variant="secondary" className="h-7 text-xs" onClick={editing.onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** An image with its OCR blocks outlined; the wrapper takes the image's displayed size so boxes line up. */
export function ImageWithBlocks({ src, alt, ...control }: { src: string; alt: string } & PageBlocksControl) {
  const { isLoaded, onLoad } = useImageLoaded(src);
  return (
    <div className="relative flex h-full w-full items-center justify-center p-4">
      <div className="relative inline-block max-h-full max-w-full">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={src}
          alt={alt}
          onLoad={onLoad}
          className="block max-h-[calc(100vh-16rem)] max-w-full object-contain"
        />
        {isLoaded && <PageBlocksLayer {...control} />}
      </div>
      {!isLoaded && <ImageLoading />}
    </div>
  );
}

/** What OCR read in one block, and (admins) a correction of it, reviewed like any OCR text correction. */
export function PageBlockDialog({
  fileId,
  fileText,
  block,
  onClose,
  onAdjustBox,
}: {
  fileId: string;
  /** The file's whole extracted text: the block is corrected in place within it. */
  fileText: string;
  block: PageBlock | null;
  onClose: () => void;
  /** Admins: start moving or resizing this block's box on the page. */
  onAdjustBox: (block: PageBlock) => void;
}) {
  const isAdmin = useIsAdmin();
  const [isEditing, setIsEditing] = useState(false);
  const canCorrect = isAdmin && block?.startOffset != null && block.endOffset != null;

  return (
    <Dialog
      open={block != null}
      onOpenChange={(open) => {
        if (!open) {
          setIsEditing(false);
          onClose();
        }
      }}
    >
      <DialogContent className="border-border bg-card sm:max-w-xl">
        <DialogHeader>
          <DialogTitle className="text-sm">
            {block?.label.replace("-", " ")} · page {block?.page}
          </DialogTitle>
          <DialogDescription className="text-xs">
            {block?.isCorrected ? "Corrected by an analyst." : "As OCR read it."}
          </DialogDescription>
        </DialogHeader>
        {block && isEditing && canCorrect ? (
          <div className="h-72 overflow-hidden rounded-md border border-border">
            <FileTextCorrection
              fileId={fileId}
              text={fileText}
              range={[block.startOffset!, block.endOffset!]}
              onDone={() => {
                setIsEditing(false);
                onClose();
              }}
            />
          </div>
        ) : (
          <>
            <p dir="auto" className="whitespace-pre-wrap rounded-md border border-border bg-muted/30 p-3 text-sm">
              {block?.text}
            </p>
            {isAdmin && block && (
              <div className="flex gap-2">
                {canCorrect && (
                  <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setIsEditing(true)}>
                    <Pencil className="h-3.5 w-3.5" /> Correct text
                  </Button>
                )}
                <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => onAdjustBox(block)}>
                  <Move className="h-3.5 w-3.5" /> Adjust box
                </Button>
              </div>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
