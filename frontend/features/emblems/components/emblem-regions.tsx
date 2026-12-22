"use client";

import { type BoxDrawing, BoxLayer, fromXywh, type NormalizedBox, toXywh } from "@/components/box-layer";
import { Button } from "@/components/ui/button";
import {
  useDrawEmblem,
  useImageEmblems,
  useRejectEmblems,
  useSetEmblemBox,
} from "@/features/emblems/hooks/use-emblems";
import type { Emblem } from "@/features/emblems/types";
import { useFileImage } from "@/features/images/api";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { cn } from "@/lib/utils";
import { Ban, Check, Move, Shield, SquareDashed, X } from "lucide-react";
import { type ReactNode, useState } from "react";

export interface EmblemRegions {
  /** The file is an image (emblems can be shown, redrawn and drawn). */
  isAvailable: boolean;
  controls: ReactNode;
  /** Hand to the viewer's `imageLayers`; null while emblems are hidden. */
  layer: ReactNode;
}

const toggleClass = (isOn: boolean, onClass: string) =>
  cn(
    "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
    isOn ? onClass : "text-muted-foreground hover:text-foreground"
  );

const isAnalystBox = (emblem: Emblem) => emblem.detectorModel === "analyst";

/** What the box says: its owner, else the words read in it. */
const emblemLabel = (emblem: Emblem) =>
  emblem.entityName ?? (emblem.wordmark ? `“${emblem.wordmark}”` : (emblem.suggestedOwner ?? "Emblem"));

function emblemSource(emblem: Emblem) {
  if (isAnalystBox(emblem)) return "Boxed by an analyst";
  return "Boxed by the local image model; Adjust box if it is off";
}

/**
 * Emblems boxed on a photo or page: click one to adjust its box or say it isn't an emblem; draw one the model
 * missed. `focusEmblemId` opens with emblems shown and that one selected.
 */
export function useEmblemRegions(
  file: { id: string; filetypeGroup?: string | null } | null,
  {
    focusEmblemId,
    onShow,
  }: {
    focusEmblemId?: string;
    /** Called when the analyst turns emblems on (the viewer brings them to the front). */
    onShow?: () => void;
  } = {}
): EmblemRegions {
  const fileId = file?.filetypeGroup === "image" ? file.id : undefined;
  const { data: image } = useFileImage(fileId);
  const { data: emblems = [] } = useImageEmblems(image?.id);
  const [isShownStored, setShown] = useLocalStorageState<boolean>("cipher:show-emblems", false);
  const [selectedId, setSelectedId] = useState<string | null>(focusEmblemId ?? null);
  const [isFocusDismissed, setFocusDismissed] = useState(false);
  const isShown = isShownStored || (!!focusEmblemId && !isFocusDismissed);
  const [adjusting, setAdjusting] = useState<Emblem | null>(null);
  const [isDrawing, setDrawing] = useState(false);
  const [drawn, setDrawn] = useState<NormalizedBox | null>(null);
  const setBox = useSetEmblemBox(() => setAdjusting(null));
  const draw = useDrawEmblem(() => {
    setDrawn(null);
    setDrawing(false);
  });
  const reject = useRejectEmblems(() => setSelectedId(null));
  const isAvailable = !!image && !!fileId;
  const isBusy = setBox.isPending || draw.isPending || reject.isPending;

  const controls = isAvailable && (
    <>
      <button
        type="button"
        onClick={() => {
          if (!isShown) onShow?.();
          setShown(!isShown);
          setFocusDismissed(true);
        }}
        title="Box the emblems (logos, crests, seals) found in the image; click one to adjust it"
        className={toggleClass(isShown, "bg-annotation/15 text-annotation")}
      >
        <Shield className="h-3.5 w-3.5 shrink-0" />
        Emblems{emblems.length ? ` (${emblems.length})` : ""}
      </button>
      {isShown && (
        <button
          type="button"
          onClick={() => {
            setDrawing(!isDrawing);
            setDrawn(null);
          }}
          title="Drag on the image around an emblem the model missed"
          className={toggleClass(isDrawing, "bg-primary/15 text-primary")}
        >
          <SquareDashed className="h-3.5 w-3.5 shrink-0" />
          Draw emblem
        </button>
      )}
    </>
  );

  const drawing: BoxDrawing | undefined =
    isDrawing && !adjusting && image
      ? {
          drawn,
          onDraw: (box) => setDrawn(box),
          toolbar: drawn && (
            <>
              <Button
                size="sm"
                className="h-7 gap-1 text-xs"
                disabled={isBusy}
                onClick={() => draw.mutate({ imageId: image.id, boundingBox: toXywh(drawn) })}
              >
                <Check size={12} /> Save emblem
              </Button>
              <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setDrawn(null)}>
                Redraw
              </Button>
            </>
          ),
        }
      : undefined;

  const layer = isAvailable && isShown && (
    <BoxLayer
      boxes={emblems.map((emblem) => ({
        key: emblem.id,
        box: fromXywh(emblem.boundingBox as { x: number; y: number; width: number; height: number }),
        isAnalyst: isAnalystBox(emblem),
        isSelected: emblem.id === selectedId,
        label: emblemLabel(emblem),
        icon: <Shield className="h-3 w-3 shrink-0" />,
        isDashed: true,
        title: emblemSource(emblem),
        onSelect: () => setSelectedId(emblem.id === selectedId ? null : emblem.id),
        toolbar: (
          <>
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1 text-xs"
              disabled={isBusy}
              onClick={() => {
                setSelectedId(null);
                setAdjusting(emblem);
              }}
            >
              <Move size={12} /> Adjust box
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-7 gap-1 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              disabled={isBusy}
              onClick={() => reject.mutate([emblem.id])}
            >
              <Ban size={12} /> Not an emblem
            </Button>
            <Button
              size="icon"
              variant="ghost"
              className="h-7 w-7"
              aria-label="Close"
              onClick={() => setSelectedId(null)}
            >
              <X size={12} />
            </Button>
          </>
        ),
      }))}
      drawing={drawing}
      editing={
        adjusting
          ? {
              key: adjusting.id,
              isSaving: setBox.isPending,
              onSave: (box) => setBox.mutate({ id: adjusting.id, boundingBox: toXywh(box) }),
              onCancel: () => setAdjusting(null),
            }
          : undefined
      }
    />
  );

  return { isAvailable, controls, layer: layer || null };
}
