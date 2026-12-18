"use client";

import { BESIDE_BOX_OVERLAY, besideBox, BoxedImage, BoxLabelMenu, BoxLayer } from "@/components/box-layer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { cn } from "@/lib/utils";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { Loader2, Move, Pencil, ScanText, SquareDashed, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";
import { useAddTextBlock, useCorrectBlock, useFileText, useRemoveTextBlock } from "../api";
import {
  PAGE_BLOCK_LABELS,
  type NormalizedBox,
  type PageBlock,
  type PageBlockLabel,
  type TextCorrectionSummary,
} from "../types";
import { CorrectionReviewDialog, FileTextCorrection } from "./file-text-correction";

/** A block being moved or resized: the analyst's new box goes to `onSave`. */
export interface PageBlockEditing {
  block: PageBlock;
  isSaving: boolean;
  onSave: (box: NormalizedBox) => void;
  onCancel: () => void;
}

/** A box drawn where OCR missed text, before its text is typed. */
export interface DrawnBox {
  page: number;
  box: NormalizedBox;
}

/** Drawing a box where OCR missed text: a drag on a page calls `onDraw`; `drawn` stays outlined meanwhile. */
export interface PageBlockDrawing {
  drawn: DrawnBox | null;
  onDraw: (drawn: DrawnBox, anchor: DOMRect) => void;
}

/** What a viewer needs to outline a file's OCR blocks (and edit one's box, or draw a new one). */
export interface PageBlocksControl {
  blocks: PageBlock[];
  onSelect: (block: PageBlock, anchor: DOMRect) => void;
  editing?: PageBlockEditing;
  drawing?: PageBlockDrawing;
}

/**
 * OCR text blocks outlined over page `page` (a PDF page or an image), placed by their 0-1 boxes inside a
 * parent the size of the page. OCR output is AI output, so the outlines use the annotation colour.
 */
export function PageBlocksLayer({ page, blocks, onSelect, editing, drawing }: PageBlocksControl & { page: number }) {
  const keyOf = (block: PageBlock) => `block-${blocks.indexOf(block)}`;
  return (
    <BoxLayer
      boxes={blocks
        .filter((block) => block.page === page)
        .map((block) => ({
          key: keyOf(block),
          box: block.box,
          isAnalyst: block.isCorrected,
          title: block.text,
          onSelect: (anchor) => onSelect(block, anchor),
        }))}
      editing={
        editing && editing.block.page === page
          ? {
              key: keyOf(editing.block),
              isSaving: editing.isSaving,
              onSave: editing.onSave,
              onCancel: editing.onCancel,
            }
          : undefined
      }
      drawing={
        drawing && {
          drawn: drawing.drawn?.page === page ? drawing.drawn.box : null,
          onDraw: (box, anchor) => drawing.onDraw({ page, box }, anchor),
        }
      }
    />
  );
}

/** An image with its OCR blocks outlined, when the file has no analysed image to show them on. */
export function ImageWithBlocks({ src, alt, ...control }: { src: string; alt: string } & PageBlocksControl) {
  return (
    <div className="h-full w-full p-4">
      <BoxedImage src={src} alt={alt} imageClassName="max-h-[calc(100vh-16rem)]">
        <PageBlocksLayer page={1} {...control} />
      </BoxedImage>
    </div>
  );
}

/** An OCR block type as a person reads it: "Section-Header" → "Section header". */
export const blockLabel = (label: string) => {
  const words = label.replaceAll("-", " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
};

/** `text` without its `[start, end)` stretch (code points). */
function withoutRange(text: string, start: number, end: number) {
  const points = Array.from(text);
  return points.slice(0, start).join("") + points.slice(end).join("");
}

/** Whether a text holds anything to read (a letter or digit), as the backend decides it. */
const hasText = (text: string) => /[\p{L}\p{N}]/u.test(text);

/** What OCR read in one block, and (admins) a correction of it, reviewed like any OCR text correction. */
export function PageBlockDialog({
  fileId,
  fileText,
  block,
  blockIndex,
  onClose,
  onAdjustBox,
  anchor,
}: {
  fileId: string;
  /** Where the block is on screen: the dialog opens beside it, not over it. */
  anchor: DOMRect | null;
  /** The file's whole extracted text: the block is corrected in place within it. */
  fileText: string;
  block: PageBlock | null;
  /** The block's place in the file's `layout`. */
  blockIndex: number;
  onClose: () => void;
  /** Admins: start moving or resizing this block's box on the page. */
  onAdjustBox: (block: PageBlock) => void;
}) {
  const isAdmin = useIsAdmin();
  const [isEditing, setIsEditing] = useState(false);
  const [review, setReview] = useState<TextCorrectionSummary | null>(null);
  const remove = useRemoveTextBlock(fileId);
  const relabel = useCorrectBlock(fileId);
  const canCorrect = isAdmin && block?.startOffset != null && block.endOffset != null;
  const [draft, setDraft] = useState<string | null>(null);
  const saveBlockText = () =>
    draft?.trim() &&
    relabel.mutate(
      { index: blockIndex, text: draft.trim() },
      {
        onSuccess: () => {
          toast.success("Box text corrected");
          setDraft(null);
          onClose();
        },
        onError: () => toast.error("Couldn't save the text"),
      }
    );
  const isAllTheText = canCorrect && !hasText(withoutRange(fileText, block.startOffset!, block.endOffset!));

  const reviewRemoval = () => remove.mutate({ index: blockIndex, dryRun: true }, { onSuccess: setReview });
  const saveRemoval = (rerun: string[]) =>
    remove.mutate(
      { index: blockIndex, rerun },
      {
        onSuccess: () => {
          toast.success("Text block removed");
          setReview(null);
          onClose();
        },
      }
    );

  return (
    <Dialog
      open={block != null}
      onOpenChange={(open) => {
        if (!open) {
          setIsEditing(false);
          setDraft(null);
          onClose();
        }
      }}
    >
      <DialogContent
        className="border-border bg-card sm:max-w-xl"
        style={besideBox(anchor, 576)}
        overlayClassName={anchor ? BESIDE_BOX_OVERLAY : undefined}
      >
        <DialogHeader>
          <DialogTitle>
            {block && blockLabel(block.label)} · page {block?.page}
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
        ) : block && draft !== null ? (
          <div className="space-y-2">
            <Textarea
              dir="auto"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              className="min-h-28 font-mono text-xs"
              autoFocus
            />
            <p className="text-[11px] text-muted-foreground">
              This box&apos;s text isn&apos;t part of the file&apos;s searchable text (OCR leaves page headers and
              footers out, and some tables read differently), so only the box changes.
            </p>
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setDraft(null)}>
                Cancel
              </Button>
              <Button
                size="sm"
                className="h-7 text-xs"
                disabled={!draft.trim() || draft.trim() === block.text || relabel.isPending}
                onClick={saveBlockText}
              >
                {relabel.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Save
              </Button>
            </div>
          </div>
        ) : (
          <>
            <p dir="auto" className="whitespace-pre-wrap rounded-md border border-border bg-muted/30 p-3 text-sm">
              {block?.text}
            </p>
            {isAdmin && block && (
              <div className="flex gap-2">
                <BoxLabelMenu
                  value={block.label as PageBlockLabel}
                  options={PAGE_BLOCK_LABELS.map((label) => ({ value: label, label: blockLabel(label) }))}
                  disabled={relabel.isPending}
                  onChange={(label) =>
                    label !== block.label &&
                    relabel.mutate(
                      { index: blockIndex, label },
                      {
                        onSuccess: () => {
                          toast.success(`Relabelled ${blockLabel(label).toLowerCase()}`);
                          onClose();
                        },
                      }
                    )
                  }
                />
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 text-xs"
                  onClick={() => (canCorrect ? setIsEditing(true) : setDraft(block.text))}
                >
                  <Pencil className="h-3.5 w-3.5" /> Correct text
                </Button>
                <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => onAdjustBox(block)}>
                  <Move className="h-3.5 w-3.5" /> Adjust box
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  className="ml-auto h-7 text-xs text-destructive hover:text-destructive"
                  disabled={remove.isPending}
                  onClick={reviewRemoval}
                  title="OCR read text where there is none: remove the box and its text"
                >
                  {remove.isPending && !review ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Trash2 className="h-3.5 w-3.5" />
                  )}
                  Not text
                </Button>
              </div>
            )}
          </>
        )}
      </DialogContent>
      <CorrectionReviewDialog
        summary={review}
        isSaving={remove.isPending}
        onSave={saveRemoval}
        onClose={() => setReview(null)}
        title="Remove this box and its text?"
        note={
          isAllTheText
            ? "This is all of the file's text: the file will have no text, and it is labelled as having none."
            : undefined
        }
      />
    </Dialog>
  );
}

/** The text in a box drawn where OCR missed some (admins): added to the file's text where it reads on the page. */
export function NewPageBlockDialog({
  fileId,
  drawn,
  anchor,
  onClose,
}: {
  fileId: string;
  drawn: DrawnBox | null;
  /** Where the drawn box is on screen: the dialog opens beside it, not over it. */
  anchor: DOMRect | null;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [review, setReview] = useState<TextCorrectionSummary | null>(null);
  const add = useAddTextBlock(fileId);
  const close = () => {
    setText("");
    setReview(null);
    onClose();
  };
  const body = drawn ? { page: drawn.page, box: drawn.box, text } : null;

  return (
    <Dialog open={drawn != null} onOpenChange={(open) => !open && close()}>
      <DialogContent
        className="border-border bg-card sm:max-w-xl"
        style={besideBox(anchor, 576)}
        overlayClassName={anchor ? BESIDE_BOX_OVERLAY : undefined}
      >
        <DialogHeader>
          <DialogTitle>New text block · page {drawn?.page}</DialogTitle>
          <DialogDescription className="text-xs">
            Type the text in the box you drew. It joins the file&apos;s text where it reads on the page.
          </DialogDescription>
        </DialogHeader>
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          spellCheck={false}
          autoComplete="off"
          dir="auto"
          autoFocus
          aria-label="Text in the box"
          className="h-40 resize-none rounded-md border border-border bg-transparent p-3 font-mono text-xs leading-relaxed text-foreground outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" className="h-7 text-xs" onClick={close}>
            Cancel
          </Button>
          <Button
            size="sm"
            className="h-7 text-xs"
            disabled={!text.trim() || add.isPending}
            onClick={() => body && add.mutate({ ...body, dryRun: true }, { onSuccess: setReview })}
          >
            {add.isPending && !review && <Loader2 className="h-3 w-3 animate-spin" />}
            Review
          </Button>
        </div>
      </DialogContent>
      <CorrectionReviewDialog
        summary={review}
        isSaving={add.isPending}
        onSave={(rerun) =>
          body &&
          add.mutate(
            { ...body, rerun },
            {
              onSuccess: () => {
                toast.success("Text block added");
                close();
              },
            }
          )
        }
        onClose={() => setReview(null)}
        title="Add this text block?"
        cancelLabel="Keep editing"
      />
    </Dialog>
  );
}

/** The OCR text regions of one file, wherever it is shown: the toolbar toggles, the page overlay and its dialogs. */
export interface TextRegions {
  /** The file has OCR'd text (its blocks may be gone, or never found): the toggles apply. */
  isAvailable: boolean;
  /** "Text regions" and, for admins while shown, "Draw box". */
  controls: ReactNode;
  /** Hand to `FileViewerContent` (`pageBlocks`); undefined while the regions are hidden. */
  pageBlocks: PageBlocksControl | undefined;
  /** The block and new-block dialogs; render once beside the viewer. */
  dialogs: ReactNode;
}

const toggleClass = (isOn: boolean, onClass: string) =>
  cn(
    "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
    isOn ? onClass : "text-muted-foreground hover:text-foreground"
  );

/**
 * Outline the blocks OCR read on a file's pages; admins can correct a block's text, move or remove it, or draw a
 * box around text OCR missed. Shared by every viewer of a file (the file page, its previews, search).
 */
export function useTextRegions(fileId: string | undefined): TextRegions {
  const { data: fileText } = useFileText(fileId);
  const isAdmin = useIsAdmin();
  const [isShown, setShown] = useLocalStorageState<boolean>("cipher:show-text-regions", false);
  const [selected, setSelected] = useState<PageBlock | null>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const [adjusting, setAdjusting] = useState<PageBlock | null>(null);
  const [isDrawing, setDrawing] = useState(false);
  const [drawn, setDrawn] = useState<DrawnBox | null>(null);
  const correctBox = useCorrectBlock(fileId ?? "");
  const blocks = fileText?.layout ?? [];
  const isAvailable = blocks.length > 0 || (fileText?.ocrPages.length ?? 0) > 0;

  const controls = isAvailable && (
    <>
      <button
        type="button"
        onClick={() => setShown(!isShown)}
        title="Outline the blocks of text OCR read; click one to see or correct it"
        className={toggleClass(isShown, "bg-annotation/15 text-annotation")}
      >
        <ScanText className="h-3.5 w-3.5 shrink-0" />
        Text regions
      </button>
      {isShown && isAdmin && (
        <button
          type="button"
          onClick={() => setDrawing(!isDrawing)}
          title="Drag on the page around text OCR missed, then type it"
          className={toggleClass(isDrawing, "bg-primary/15 text-primary")}
        >
          <SquareDashed className="h-3.5 w-3.5 shrink-0" />
          Draw box
        </button>
      )}
    </>
  );

  const pageBlocks: PageBlocksControl | undefined =
    isShown && isAvailable
      ? {
          blocks,
          onSelect: (block, at) => {
            setAnchor(at);
            setSelected(block);
          },
          drawing:
            isDrawing && !adjusting
              ? {
                  drawn,
                  onDraw: (box, at) => {
                    setAnchor(at);
                    setDrawn(box);
                  },
                }
              : undefined,
          editing: adjusting
            ? {
                block: adjusting,
                isSaving: correctBox.isPending,
                onSave: (box) =>
                  correctBox.mutate({ index: blocks.indexOf(adjusting), box }, { onSuccess: () => setAdjusting(null) }),
                onCancel: () => setAdjusting(null),
              }
            : undefined,
        }
      : undefined;

  const dialogs = fileId && fileText && (
    <>
      <NewPageBlockDialog fileId={fileId} drawn={drawn} anchor={anchor} onClose={() => setDrawn(null)} />
      <PageBlockDialog
        fileId={fileId}
        anchor={anchor}
        fileText={fileText.text}
        block={selected}
        blockIndex={selected ? blocks.indexOf(selected) : -1}
        onClose={() => setSelected(null)}
        onAdjustBox={(block) => {
          setSelected(null);
          setAdjusting(block);
        }}
      />
    </>
  );

  return { isAvailable, controls, pageBlocks, dialogs };
}
