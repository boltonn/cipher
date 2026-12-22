"use client";

import { BESIDE_BOX_OVERLAY, besideBox, BoxedImage, BoxLabelMenu, BoxLayer } from "@/components/box-layer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { humanErrorMessage } from "@/lib/api-client";
import { isAxiosError } from "axios";
import { cn } from "@/lib/utils";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { Combine, Loader2, Pencil, ScanText, SquareDashed, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";
import {
  useAddTextBlock,
  useCorrectBlock,
  useCorrectFileText,
  useFileText,
  useMergeBlocks,
  useRemoveTextBlock,
} from "../api";
import {
  PAGE_BLOCK_LABELS,
  type NormalizedBox,
  type PageBlock,
  type PageBlockLabel,
  type TextCorrectionSummary,
} from "../types";
import { CorrectionReviewDialog } from "./file-text-correction";
import { EntityMentionText } from "@/features/entities/components/entity-mention-text";

/** A block being moved or resized: the analyst's new box goes to `onSave`, or `onChange` (saved by its dialog). */
export interface PageBlockEditing {
  block: PageBlock;
  isSaving: boolean;
  onSave?: (box: NormalizedBox) => void;
  onChange?: (box: NormalizedBox) => void;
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
  /** Blocks picked to merge, outlined as selected. */
  selectedBlocks?: PageBlock[];
  /** Drawn over the viewer's other box layers (emblems, plates): the layer turned on last is on top. */
  isOnTop?: boolean;
}

/**
 * OCR text blocks outlined over page `page` (a PDF page or an image), placed by their 0-1 boxes inside a
 * parent the size of the page. OCR output is AI output, so the outlines use the annotation colour.
 */
export function PageBlocksLayer({
  page,
  blocks,
  onSelect,
  editing,
  drawing,
  selectedBlocks,
}: PageBlocksControl & { page: number }) {
  const keyOf = (block: PageBlock) => `block-${blocks.indexOf(block)}`;
  return (
    <BoxLayer
      boxes={blocks
        .filter((block) => block.page === page)
        .map((block) => ({
          key: keyOf(block),
          box: block.box,
          isAnalyst: block.isCorrected,
          isSelected: selectedBlocks?.includes(block),
          title: `Text region: ${block.text}`,
          onSelect: (anchor) => onSelect(block, anchor),
        }))}
      editing={
        editing && editing.block.page === page
          ? {
              key: keyOf(editing.block),
              isSaving: editing.isSaving,
              onSave: editing.onSave,
              onChange: editing.onChange,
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

/**
 * What OCR read in one block, with the names found in it highlighted; admins fix it in one go: drag the box or its
 * corners on the page (`draftBox`), edit the text here, and save both together. A change to text that is part of
 * the file's searchable text is reviewed like any OCR text correction first.
 */
export function PageBlockDialog({
  fileId,
  datasetId,
  fileText,
  block,
  blockIndex,
  draftBox,
  onClose,
  onMerge,
  anchor,
}: {
  fileId: string;
  /** The file's dataset: names found in the block are highlighted. */
  datasetId?: string;
  /** Where the block is on screen: the dialog opens beside it, not over it. */
  anchor: DOMRect | null;
  /** The file's whole extracted text: the block is corrected in place within it. */
  fileText: string;
  block: PageBlock | null;
  /** The block's place in the file's `layout`. */
  blockIndex: number;
  /** The box as the analyst has dragged it on the page, while this dialog is open (null: unchanged). */
  draftBox: NormalizedBox | null;
  onClose: () => void;
  /** Admins: start picking other blocks to merge this one with. */
  onMerge: (block: PageBlock) => void;
}) {
  const isAdmin = useIsAdmin();
  const [draft, setDraft] = useState<string | null>(null);
  const [removal, setRemoval] = useState<TextCorrectionSummary | null>(null);
  const [textReview, setTextReview] = useState<TextCorrectionSummary | null>(null);
  const remove = useRemoveTextBlock(fileId);
  const update = useCorrectBlock(fileId);
  const correct = useCorrectFileText(fileId);
  const isInText = block?.startOffset != null && block.endOffset != null;
  const points = Array.from(fileText);
  const original =
    block && isInText ? points.slice(block.startOffset!, block.endOffset!).join("") : (block?.text ?? "");
  const isTextChanged = draft !== null && draft.trim() !== "" && draft !== original;
  const isBoxChanged = draftBox !== null;
  const isSaving = update.isPending || correct.isPending;
  const isAllTheText = block && isInText && !hasText(withoutRange(fileText, block.startOffset!, block.endOffset!));

  const close = () => {
    setDraft(null);
    onClose();
  };
  const done = (message: string) => {
    toast.success(message);
    setTextReview(null);
    close();
  };
  const failed = (error: Error) =>
    toast.error("Couldn't save", { description: isAxiosError(error) ? humanErrorMessage(error) : error.message });
  const saveBox = (message: string) =>
    isBoxChanged
      ? update.mutate({ index: blockIndex, box: draftBox }, { onSuccess: () => done(message), onError: failed })
      : done(message);
  const content =
    block && isInText && draft !== null
      ? points.slice(0, block.startOffset!).join("") + draft + points.slice(block.endOffset!).join("")
      : "";

  const save = () => {
    if (isTextChanged && isInText) {
      correct.mutate({ content, dryRun: true }, { onSuccess: setTextReview, onError: failed });
    } else if (isTextChanged) {
      update.mutate(
        { index: blockIndex, text: draft!.trim(), ...(isBoxChanged ? { box: draftBox } : {}) },
        { onSuccess: () => done("Text region corrected"), onError: failed }
      );
    } else {
      saveBox("Box moved");
    }
  };
  const saveText = (rerun: string[]) =>
    correct.mutate(
      { content, rerun },
      {
        onSuccess: (summary) =>
          saveBox(`Text corrected${summary.fileCount > 1 ? ` on ${summary.fileCount} copies` : ""}`),
        onError: failed,
      }
    );

  const reviewRemoval = () => remove.mutate({ index: blockIndex, dryRun: true }, { onSuccess: setRemoval });
  const saveRemoval = (rerun: string[]) =>
    remove.mutate(
      { index: blockIndex, rerun },
      {
        onSuccess: () => {
          toast.success("Text block removed");
          setRemoval(null);
          close();
        },
      }
    );

  return (
    <Dialog open={block != null} modal={!isAdmin} onOpenChange={(open) => !open && close()}>
      <DialogContent
        className="border-border bg-card sm:max-w-xl"
        style={besideBox(anchor, 576)}
        overlayClassName={anchor ? BESIDE_BOX_OVERLAY : undefined}
        // the box is dragged on the page while this stays open
        onInteractOutside={(event) => {
          if ((event.target as Element | null)?.closest?.("[data-box-layer]")) event.preventDefault();
        }}
      >
        <DialogHeader>
          <DialogTitle>
            {block && blockLabel(block.label)} · page {block?.page}
          </DialogTitle>
          <DialogDescription className="text-xs">
            {block?.isCorrected ? "Corrected by an analyst." : "As OCR read it."}
            {isAdmin && " Drag the box or its corners on the page to fit the text."}
          </DialogDescription>
        </DialogHeader>
        {block && draft !== null ? (
          <div className="space-y-1">
            <Textarea
              dir="auto"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              className="min-h-28 font-mono text-xs"
              autoFocus
            />
            {!isInText && (
              <p className="text-[11px] text-muted-foreground">
                This box&apos;s text isn&apos;t part of the file&apos;s searchable text (OCR leaves page headers and
                footers out, and some tables read differently), so only the box changes.
              </p>
            )}
          </div>
        ) : block && isInText && datasetId ? (
          <EntityMentionText
            fileId={fileId}
            datasetId={datasetId}
            range={{ start: block.startOffset!, end: block.endOffset! }}
            className="max-h-60 overflow-auto rounded-md border border-border bg-muted/30 p-3 text-sm"
          />
        ) : (
          <p dir="auto" className="whitespace-pre-wrap rounded-md border border-border bg-muted/30 p-3 text-sm">
            {block?.text}
          </p>
        )}
        {isAdmin && block && (
          <div className="flex flex-wrap items-center gap-2">
            <BoxLabelMenu
              value={block.label as PageBlockLabel}
              options={PAGE_BLOCK_LABELS.map((label) => ({ value: label, label: blockLabel(label) }))}
              disabled={update.isPending}
              onChange={(label) =>
                label !== block.label &&
                update.mutate(
                  { index: blockIndex, label },
                  { onSuccess: () => toast.success(`Relabelled ${blockLabel(label).toLowerCase()}`) }
                )
              }
            />
            {draft === null && (
              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setDraft(original)}>
                <Pencil className="h-3.5 w-3.5" /> Edit text
              </Button>
            )}
            <Button
              size="sm"
              variant="outline"
              className="h-7 text-xs"
              onClick={() => onMerge(block)}
              title="It's one region read in pieces (a logo's words): click the other pieces, then merge"
            >
              <Combine className="h-3.5 w-3.5" /> Merge
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-7 text-xs text-destructive hover:text-destructive"
              disabled={remove.isPending}
              onClick={reviewRemoval}
              title="OCR read text where there is none: remove the box and its text"
            >
              {remove.isPending && !removal ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="h-3.5 w-3.5" />
              )}
              Not text
            </Button>
            <div className="ml-auto flex gap-2">
              <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={close}>
                Cancel
              </Button>
              <Button
                size="sm"
                className="h-7 text-xs"
                disabled={(!isTextChanged && !isBoxChanged) || isSaving}
                onClick={save}
              >
                {isSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Save
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
      <CorrectionReviewDialog
        summary={textReview}
        isSaving={correct.isPending}
        onSave={saveText}
        onClose={() => setTextReview(null)}
      />
      <CorrectionReviewDialog
        summary={removal}
        isSaving={remove.isPending}
        onSave={saveRemoval}
        onClose={() => setRemoval(null)}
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
export function useTextRegions(
  fileId: string | undefined,
  {
    onShow,
    isOnTop = false,
    isImage = false,
    datasetId,
  }: {
    /** The file's dataset: names found in a block are highlighted in its dialog. */
    datasetId?: string;
    /** The file is an image: text can be drawn on it even before OCR reads any (or when it found none). */
    isImage?: boolean;
    /** Called when the analyst turns text regions on (the viewer brings them to the front). */
    onShow?: () => void;
    /** Draw text regions over the viewer's other box layers. */
    isOnTop?: boolean;
  } = {}
): TextRegions {
  const { data: fileText } = useFileText(fileId);
  const isAdmin = useIsAdmin();
  const [isShown, setShown] = useLocalStorageState<boolean>("cipher:show-text-regions", false);
  const [selected, setSelected] = useState<PageBlock | null>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const [draftBox, setDraftBox] = useState<NormalizedBox | null>(null);
  const [isDrawing, setDrawing] = useState(false);
  const [drawn, setDrawn] = useState<DrawnBox | null>(null);
  const [merging, setMerging] = useState<PageBlock[] | null>(null);
  const merge = useMergeBlocks(fileId ?? "");
  const blocks = fileText?.layout ?? [];
  const isAvailable =
    blocks.length > 0 ||
    (fileText?.ocrPages.length ?? 0) > 0 ||
    (fileText?.imagePages.length ?? 0) > 0 ||
    (isImage && isAdmin);

  const controls = isAvailable && (
    <>
      <button
        type="button"
        onClick={() => {
          if (!isShown) onShow?.();
          setShown(!isShown);
        }}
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
      {merging && (
        <span className="ml-1 flex items-center gap-1 rounded-md bg-primary/10 px-2 py-0.5 text-xs text-primary">
          <Combine className="h-3.5 w-3.5 shrink-0" />
          {merging.length < 2 ? "Click the other pieces" : `${merging.length} picked`}
          <Button
            size="sm"
            className="ml-1 h-6 px-2 text-[11px]"
            disabled={merging.length < 2 || merge.isPending}
            onClick={() =>
              merge.mutate(
                merging.map((block) => blocks.indexOf(block)),
                {
                  onSuccess: () => {
                    toast.success(`Merged ${merging.length} text regions`);
                    setMerging(null);
                  },
                  onError: (error) =>
                    toast.error("Couldn't merge", {
                      description: isAxiosError(error) ? humanErrorMessage(error) : error.message,
                    }),
                }
              )
            }
          >
            Merge
          </Button>
          <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px]" onClick={() => setMerging(null)}>
            Cancel
          </Button>
        </span>
      )}
    </>
  );

  const pageBlocks: PageBlocksControl | undefined =
    isShown && isAvailable
      ? {
          blocks,
          isOnTop,
          selectedBlocks: merging ?? undefined,
          onSelect: (block, at) => {
            if (merging) {
              setMerging(merging.includes(block) ? merging.filter((picked) => picked !== block) : [...merging, block]);
              return;
            }
            setAnchor(at);
            setDraftBox(null);
            setSelected(block);
          },
          drawing:
            isDrawing && !selected
              ? {
                  drawn,
                  onDraw: (box, at) => {
                    setAnchor(at);
                    setDrawn(box);
                  },
                }
              : undefined,
          editing:
            isAdmin && selected && blocks.includes(selected)
              ? { block: selected, isSaving: false, onChange: setDraftBox, onCancel: () => setSelected(null) }
              : undefined,
        }
      : undefined;

  const dialogs = fileId && (
    <>
      <NewPageBlockDialog fileId={fileId} drawn={drawn} anchor={anchor} onClose={() => setDrawn(null)} />
      {fileText && (
        <PageBlockDialog
          key={selected ? blocks.indexOf(selected) : -1}
          fileId={fileId}
          datasetId={datasetId}
          anchor={anchor}
          fileText={fileText.text}
          block={selected}
          blockIndex={selected ? blocks.indexOf(selected) : -1}
          draftBox={draftBox}
          onClose={() => {
            setSelected(null);
            setDraftBox(null);
          }}
          onMerge={(block) => {
            setSelected(null);
            setMerging([block]);
          }}
        />
      )}
    </>
  );

  return { isAvailable, controls, pageBlocks, dialogs };
}
