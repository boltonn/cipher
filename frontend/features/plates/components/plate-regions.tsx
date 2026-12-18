"use client";

import {
  BESIDE_BOX_OVERLAY,
  besideBox,
  type BoxDrawing,
  BoxLayer,
  fromXywh,
  type NormalizedBox,
  toXywh,
} from "@/components/box-layer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { mentionsService } from "@/features/entities/api";
import { useCreateMention, useDeleteMention, useUpdateMention } from "@/features/entities/hooks/use-mentions";
import type { Mention } from "@/features/entities/types";
import { useFileImage } from "@/features/images/api";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { cn } from "@/lib/utils";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Loader2, Move, RectangleHorizontal, SquareDashed, Trash2 } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";

const PLATE_PARAMS = { mentionedType: "image", selectorType: "licensePlate" } as const;

/** The license plates read on (or drawn on) one file's photo. */
function useFilePlates(fileId: string | undefined) {
  return useQuery({
    queryKey: ["mentions", "file", fileId, "plates"],
    queryFn: () => mentionsService.list({ fileId, ...PLATE_PARAMS, limit: 100 }),
    enabled: !!fileId,
    select: (page) => page.data.filter((mention) => mention.boundingBox),
  });
}

const isAnalystPlate = (plate: Mention) => plate.extractor === "manual";

/** Where a plate's text came from, in a line. */
function plateSource(plate: Mention) {
  if (isAnalystPlate(plate)) return "Added or corrected by an analyst.";
  const sure = plate.extractionConfidence != null ? ` · ${Math.round(plate.extractionConfidence * 100)}% sure` : "";
  return plate.entityId
    ? `Read by the plate model${sure}.`
    : `Suggestion: the plate model wasn't sure of this read${sure}.`;
}

/** One plate: its text read, corrected or confirmed, its box moved, or "not a plate". */
function PlateDialog({
  plate,
  anchor,
  onClose,
  onAdjustBox,
}: {
  plate: Mention | null;
  /** Where the plate is on screen: the dialog opens beside it, not over it. */
  anchor: DOMRect | null;
  onClose: () => void;
  onAdjustBox: (plate: Mention) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  const update = useUpdateMention();
  const remove = useDeleteMention();
  const value = text ?? plate?.surfaceText ?? "";
  const isChanged = !!plate && value.trim() !== plate.surfaceText;
  const isUnconfirmed = !!plate && !plate.entityId;
  const close = () => {
    setText(null);
    onClose();
  };
  const save = () =>
    plate &&
    update.mutate(
      { id: plate.id, payload: { surfaceText: value.trim() } },
      {
        onSuccess: (saved) => {
          toast.success(
            saved.entityId ? "Plate saved and linked" : "Plate saved; its text isn't a plate the check accepts"
          );
          close();
        },
      }
    );

  return (
    <Dialog open={plate != null} onOpenChange={(open) => !open && close()}>
      <DialogContent
        className="border-border bg-card sm:max-w-md"
        style={besideBox(anchor, 448)}
        overlayClassName={anchor ? BESIDE_BOX_OVERLAY : undefined}
      >
        <DialogHeader>
          <DialogTitle>License plate</DialogTitle>
          <DialogDescription className="text-xs">
            {plate && plateSource(plate)}
            {plate?.context && <span className="block">{plate.context}</span>}
          </DialogDescription>
        </DialogHeader>
        <Input
          value={value}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => event.key === "Enter" && (isChanged || isUnconfirmed) && save()}
          autoComplete="off"
          spellCheck={false}
          aria-label="Plate text"
          className={cn(
            "h-9 font-mono text-sm uppercase",
            plate && !isAnalystPlate(plate) && !isChanged && "border-annotation/50 bg-annotation/5"
          )}
        />
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            className="h-7 text-xs"
            disabled={!value.trim() || (!isChanged && !isUnconfirmed) || update.isPending}
            onClick={save}
            title={isChanged ? "Save the corrected text and link the plate" : "Confirm the read and link the plate"}
          >
            {update.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {isChanged ? "Save" : "Confirm"}
          </Button>
          <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => plate && onAdjustBox(plate)}>
            <Move className="h-3.5 w-3.5" /> Adjust box
          </Button>
          {plate?.entityId && (
            <Button size="sm" variant="ghost" className="h-7 text-xs" asChild>
              <Link href={`/entities/${plate.entityId}`}>
                <ExternalLink className="h-3.5 w-3.5" /> Open plate
              </Link>
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            className="ml-auto h-7 text-xs text-destructive hover:text-destructive"
            disabled={remove.isPending}
            onClick={() =>
              plate &&
              remove.mutate(plate.id, {
                onSuccess: () => {
                  toast.success("Plate removed");
                  close();
                },
              })
            }
            title="The model boxed something that isn't a license plate"
          >
            {remove.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
            Not a plate
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** The text of a plate drawn where the model missed one; it is linked to its plate on save. */
function NewPlateDialog({
  fileId,
  imageId,
  drawn,
  anchor,
  onClose,
}: {
  fileId: string;
  imageId: string;
  drawn: NormalizedBox | null;
  /** Where the drawn box is on screen: the dialog opens beside it, not over it. */
  anchor: DOMRect | null;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const close = () => {
    setText("");
    onClose();
  };
  const create = useCreateMention();
  const save = () =>
    drawn &&
    text.trim() &&
    create.mutate(
      {
        mentionedType: "image",
        mentionedId: imageId,
        fileId,
        surfaceText: text.trim(),
        entityType: "selector",
        selectorType: "licensePlate",
        boundingBox: toXywh(drawn),
      },
      {
        onSuccess: () => {
          toast.success("Plate added");
          close();
        },
      }
    );

  return (
    <Dialog open={drawn != null} onOpenChange={(open) => !open && close()}>
      <DialogContent
        className="border-border bg-card sm:max-w-md"
        style={besideBox(anchor, 448)}
        overlayClassName={anchor ? BESIDE_BOX_OVERLAY : undefined}
      >
        <DialogHeader>
          <DialogTitle>New license plate</DialogTitle>
          <DialogDescription className="text-xs">Type the plate in the box you drew.</DialogDescription>
        </DialogHeader>
        <Input
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => event.key === "Enter" && save()}
          autoFocus
          autoComplete="off"
          spellCheck={false}
          aria-label="Plate text"
          className="h-9 font-mono text-sm uppercase"
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" className="h-7 text-xs" onClick={close}>
            Cancel
          </Button>
          <Button size="sm" className="h-7 text-xs" disabled={!text.trim() || create.isPending} onClick={save}>
            {create.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Add plate
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** One photo's plates, wherever the file is shown: the toolbar toggles, the box layer and its dialogs. */
export interface PlateRegions {
  /** License plates were read on the photo (only then are the toggles shown). */
  isAvailable: boolean;
  controls: ReactNode;
  /** Hand to `FileViewerContent` (`imageLayers`); null while plates are hidden. */
  layer: ReactNode;
  dialogs: ReactNode;
}

const toggleClass = (isOn: boolean, onClass: string) =>
  cn(
    "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
    isOn ? onClass : "text-muted-foreground hover:text-foreground"
  );

/**
 * License plates boxed on a photo: click one to correct or confirm its text, move its box or say it isn't a
 * plate; draw a box where the model missed one. Shared by every viewer of a file.
 */
export function usePlateRegions(file: { id: string; filetypeGroup?: string | null } | null): PlateRegions {
  const fileId = file?.filetypeGroup === "image" ? file.id : undefined;
  const { data: image } = useFileImage(fileId);
  const [isShown, setShown] = useLocalStorageState<boolean>("cipher:show-plates", false);
  const { data: plates = [] } = useFilePlates(image ? fileId : undefined);
  const [selected, setSelected] = useState<Mention | null>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const [adjusting, setAdjusting] = useState<Mention | null>(null);
  const [isDrawing, setDrawing] = useState(false);
  const [drawn, setDrawn] = useState<NormalizedBox | null>(null);
  const update = useUpdateMention();
  const isAvailable = !!image && !!fileId && plates.length > 0;

  const controls = isAvailable && (
    <>
      <button
        type="button"
        onClick={() => setShown(!isShown)}
        title="Box the license plates read on the photo; click one to check it"
        className={toggleClass(isShown, "bg-annotation/15 text-annotation")}
      >
        <RectangleHorizontal className="h-3.5 w-3.5 shrink-0" />
        License plates ({plates.length})
      </button>
      {isShown && (
        <button
          type="button"
          onClick={() => setDrawing(!isDrawing)}
          title="Drag on the photo around a plate the model missed, then type it"
          className={toggleClass(isDrawing, "bg-primary/15 text-primary")}
        >
          <SquareDashed className="h-3.5 w-3.5 shrink-0" />
          Draw plate
        </button>
      )}
    </>
  );

  const drawing: BoxDrawing | undefined =
    isDrawing && !adjusting
      ? {
          drawn,
          onDraw: (box, at) => {
            setAnchor(at);
            setDrawn(box);
          },
        }
      : undefined;
  const layer = isAvailable && isShown && (
    <BoxLayer
      boxes={plates.map((plate) => ({
        key: plate.id,
        box: fromXywh(plate.boundingBox!),
        isAnalyst: isAnalystPlate(plate),
        label: plate.entityId || isAnalystPlate(plate) ? plate.surfaceText : `${plate.surfaceText}?`,
        title: plateSource(plate),
        onSelect: (at) => {
          setAnchor(at);
          setSelected(plate);
        },
      }))}
      drawing={drawing}
      editing={
        adjusting
          ? {
              key: adjusting.id,
              isSaving: update.isPending,
              onSave: (box) =>
                update.mutate(
                  { id: adjusting.id, payload: { boundingBox: toXywh(box) } },
                  { onSuccess: () => setAdjusting(null) }
                ),
              onCancel: () => setAdjusting(null),
            }
          : undefined
      }
    />
  );

  const dialogs = isAvailable && image && fileId && (
    <>
      <PlateDialog
        plate={selected}
        anchor={anchor}
        onClose={() => setSelected(null)}
        onAdjustBox={(plate) => {
          setSelected(null);
          setAdjusting(plate);
        }}
      />
      <NewPlateDialog fileId={fileId} imageId={image.id} drawn={drawn} anchor={anchor} onClose={() => setDrawn(null)} />
    </>
  );

  return { isAvailable, controls, layer: layer || null, dialogs };
}
