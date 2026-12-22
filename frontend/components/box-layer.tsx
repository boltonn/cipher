"use client";

import { ImageLoading, useImageLoaded } from "@/components/image-loading";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Check, ChevronDown, Loader2, Tag } from "lucide-react";
import { createContext, type CSSProperties, Fragment, type ReactNode, use, useRef, useState } from "react";

/** A box on a page or photo, as 0-1 fractions of it (top-left origin). */
export interface NormalizedBox {
  xmin: number;
  ymin: number;
  xmax: number;
  ymax: number;
}

/** One labelled region: read by a model (annotation colour) or drawn / confirmed by an analyst. */
export interface LayerBox {
  key: string;
  box: NormalizedBox;
  isAnalyst?: boolean;
  isSelected?: boolean;
  /** Shown on the box, e.g. a plate's text or a field's name. */
  label?: string;
  /** Before the label, so a layer's boxes read as its own when layers overlap (the layer's toggle icon). */
  icon?: ReactNode;
  /** Outline style: a container's dashed (an emblem around its lettering), text regions solid. */
  isDashed?: boolean;
  title?: string;
  /** Called with where the box is on screen, so its dialog can open beside it (`besideBox`). */
  onSelect?: (anchor: DOMRect) => void;
  /** Shown under the box while it is selected: its label menu and actions (`BoxToolbar`). */
  toolbar?: ReactNode;
}

/**
 * Stacking across every shown layer: the smaller box on top, so a box inside another (a text region inside an
 * emblem) can always be clicked whichever layer was turned on last. Kept under toolbars (z-40).
 */
function stackOf(box: NormalizedBox) {
  const area = Math.max((box.xmax - box.xmin) * (box.ymax - box.ymin), 1e-6);
  return 21 + Math.min(8, Math.floor(-Math.log2(area)));
}

/**
 * A box being moved or resized: the new box goes to `onSave` (Save / Cancel under it), or, when the box is saved
 * from elsewhere (a dialog with its text), to `onChange` after each drag, with no buttons on the page.
 */
export interface BoxEditing {
  key: string;
  isSaving: boolean;
  onSave?: (box: NormalizedBox) => void;
  onChange?: (box: NormalizedBox) => void;
  onCancel: () => void;
}

/** Drawing a new box: a drag calls `onDraw`; `drawn` stays outlined until it is saved or dropped. */
export interface BoxDrawing {
  drawn: NormalizedBox | null;
  /** Called with the box and where it is on screen (for `besideBox`). */
  onDraw: (box: NormalizedBox, anchor: DOMRect) => void;
  /** Shown under the drawn box until it is saved or dropped, e.g. "which field is this?". */
  toolbar?: ReactNode;
}

export function boxStyle(box: NormalizedBox) {
  return {
    left: `${box.xmin * 100}%`,
    top: `${box.ymin * 100}%`,
    width: `${(box.xmax - box.xmin) * 100}%`,
    height: `${(box.ymax - box.ymin) * 100}%`,
  };
}

/** A box in the `{x, y, width, height}` shape face and plate boxes are stored in. */
export type XywhBox = { x: number; y: number; width: number; height: number };
export const fromXywh = (box: XywhBox): NormalizedBox => ({
  xmin: box.x,
  ymin: box.y,
  xmax: box.x + box.width,
  ymax: box.y + box.height,
});
export const toXywh = (box: NormalizedBox): XywhBox => ({
  x: box.xmin,
  y: box.ymin,
  width: box.xmax - box.xmin,
  height: box.ymax - box.ymin,
});

/** `box` on a page turned `turn` degrees counter-clockwise (0/90/180/270), as fractions of the turned page. */
export function turnBox(box: NormalizedBox, turn: number): NormalizedBox {
  const point = (x: number, y: number): [number, number] =>
    turn === 90 ? [y, 1 - x] : turn === 180 ? [1 - x, 1 - y] : turn === 270 ? [1 - y, x] : [x, y];
  const [x1, y1] = point(box.xmin, box.ymin);
  const [x2, y2] = point(box.xmax, box.ymax);
  return { xmin: Math.min(x1, x2), ymin: Math.min(y1, y2), xmax: Math.max(x1, x2), ymax: Math.max(y1, y2) };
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

/** Degrees (0, 90, 180, 270, clockwise) the page under a `BoxLayer` is shown turned by CSS; pointer maths undoes it. */
export const BoxTurnContext = createContext(0);

/** A screen point as 0-1 fractions of the upright page, whose on-screen (turned) rectangle is `page`. */
function unturned(page: DOMRect, clientX: number, clientY: number, turn: number) {
  const dx = clientX - (page.left + page.width / 2);
  const dy = clientY - (page.top + page.height / 2);
  const [x, y] = turn === 90 ? [dy, -dx] : turn === 180 ? [-dx, -dy] : turn === 270 ? [-dy, dx] : [dx, dy];
  const [width, height] = turn % 180 ? [page.height, page.width] : [page.width, page.height];
  return { x: x / width + 0.5, y: y / height + 0.5 };
}

/** Where the pointer is on `page`, as 0-1 fractions of the upright page kept on it. */
function pointOn(page: DOMRect, event: React.PointerEvent<HTMLElement>, turn: number) {
  const { x, y } = unturned(page, event.clientX, event.clientY, turn);
  return { x: clamp(x, 0, 1), y: clamp(y, 0, 1) };
}

/** Drag across the page to draw a box; a click without a drag draws nothing. */
function DrawSurface({ onDraw }: { onDraw: BoxDrawing["onDraw"] }) {
  const [box, setBox] = useState<NormalizedBox | null>(null);
  const start = useRef<{ x: number; y: number; page: DOMRect } | null>(null);
  const preview = useRef<HTMLDivElement>(null);
  const turn = use(BoxTurnContext);

  const onPointerDown = (event: React.PointerEvent<HTMLElement>) => {
    event.preventDefault();
    const page = event.currentTarget.getBoundingClientRect();
    start.current = { ...pointOn(page, event, turn), page };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: React.PointerEvent<HTMLElement>) => {
    if (!start.current) return;
    const { x, y } = pointOn(start.current.page, event, turn);
    const { x: x0, y: y0 } = start.current;
    setBox({ xmin: Math.min(x0, x), ymin: Math.min(y0, y), xmax: Math.max(x0, x), ymax: Math.max(y0, y) });
  };
  const onPointerUp = () => {
    const anchor = preview.current?.getBoundingClientRect();
    start.current = null;
    if (anchor && box && box.xmax - box.xmin >= MIN_SIDE && box.ymax - box.ymin >= MIN_SIDE) onDraw(box, anchor);
    setBox(null);
  };

  return (
    <div
      className="pointer-events-auto absolute inset-0 z-30 cursor-crosshair touch-none"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
    >
      {box && (
        <div
          ref={preview}
          className="absolute rounded-[2px] border-2 border-dashed border-primary bg-primary/10"
          style={boxStyle(box)}
        />
      )}
    </div>
  );
}

/** A box dragged to move and by its corners to resize, with Save / Cancel under it. */
function BoxEditor({ initial, editing }: { initial: NormalizedBox; editing: BoxEditing }) {
  const [box, setBox] = useState(initial);
  const drag = useRef<{ mode: DragMode; x: number; y: number; start: NormalizedBox; page: DOMRect } | null>(null);
  const turn = use(BoxTurnContext);

  const startDrag = (event: React.PointerEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();
    const page = event.currentTarget.closest("[data-box-layer]")?.getBoundingClientRect();
    if (!page) return;
    const mode = (event.currentTarget.dataset.drag ?? "move") as DragMode;
    drag.current = { mode, x: event.clientX, y: event.clientY, start: box, page };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const moveDrag = (event: React.PointerEvent<HTMLElement>) => {
    const current = drag.current;
    if (!current) return;
    const from = unturned(current.page, current.x, current.y, turn);
    const to = unturned(current.page, event.clientX, event.clientY, turn);
    const [dx, dy] = [to.x - from.x, to.y - from.y];
    setBox(dragged(current.start, current.mode, dx, dy));
  };
  const dragProps = {
    onPointerDown: startDrag,
    onPointerMove: moveDrag,
    onPointerUp: () => {
      if (drag.current) editing.onChange?.(box);
      drag.current = null;
    },
  };

  return (
    <div
      className="pointer-events-auto absolute z-30 cursor-move touch-none rounded-[2px] border-2 border-primary bg-primary/10"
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
      {editing.onSave && (
        <div
          className={cn("absolute flex gap-1 whitespace-nowrap", toolbarPlace(box, 0.9))}
          onPointerDown={(event) => event.stopPropagation()}
        >
          <Button size="sm" className="h-7 text-xs" disabled={editing.isSaving} onClick={() => editing.onSave?.(box)}>
            {editing.isSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
            Save box
          </Button>
          <Button size="sm" variant="secondary" className="h-7 text-xs" onClick={editing.onCancel}>
            Cancel
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * Labelled boxes over a page or photo, inside a parent the size of it: read by a model (annotation colour) or
 * an analyst's (primary). One box can be moved / resized (`editing`), or a new one drawn (`drawing`). Layers
 * stack: only their boxes take the pointer, so faces, text regions, plates and fields can all be shown at once.
 * The layer itself sets no z-index, so boxes of all layers stack together, the smaller on top (`stackOf`).
 */
export function BoxLayer({
  boxes,
  editing,
  drawing,
}: {
  boxes: LayerBox[];
  editing?: BoxEditing;
  drawing?: BoxDrawing;
}) {
  return (
    <div data-box-layer className="pointer-events-none absolute inset-0">
      {drawing && !drawing.drawn && <DrawSurface onDraw={drawing.onDraw} />}
      {drawing?.drawn && (
        <div
          className="absolute z-30 rounded-[2px] border-2 border-dashed border-primary bg-primary/10"
          style={boxStyle(drawing.drawn)}
        >
          {drawing.toolbar && <ToolbarSlot box={drawing.drawn}>{drawing.toolbar}</ToolbarSlot>}
        </div>
      )}
      {boxes.map((item) =>
        item.key === editing?.key ? (
          <BoxEditor key={item.key} initial={item.box} editing={editing} />
        ) : (
          <Fragment key={item.key}>
            <button
              key={item.key}
              type="button"
              title={item.title}
              disabled={!!editing || !!drawing || !item.onSelect}
              onClick={(event) => item.onSelect?.(event.currentTarget.getBoundingClientRect())}
              className={cn(
                "pointer-events-auto absolute rounded-[2px] border transition-colors disabled:pointer-events-none",
                (editing || drawing) && "opacity-40",
                item.isAnalyst
                  ? "border-primary/70 hover:bg-primary/10"
                  : "border-annotation/70 hover:bg-annotation/15",
                item.isDashed && "border-dashed",
                item.isSelected && (item.isAnalyst ? "border-2 border-primary" : "border-2 border-annotation")
              )}
              style={{ ...boxStyle(item.box), zIndex: stackOf(item.box) }}
            >
              {item.label && (
                <span
                  className={cn(
                    "absolute bottom-full left-0 mb-0.5 flex max-w-48 items-center gap-0.5 whitespace-nowrap rounded-sm px-1 py-px text-[11px] font-medium leading-tight",
                    item.isAnalyst ? "bg-primary text-primary-foreground" : "bg-annotation text-annotation-foreground"
                  )}
                >
                  {item.icon}
                  <span className="truncate">{item.label}</span>
                </span>
              )}
            </button>
            {item.isSelected && item.toolbar && !editing && !drawing && (
              <div className="absolute z-40" style={boxStyle(item.box)}>
                <ToolbarSlot box={item.box}>{item.toolbar}</ToolbarSlot>
              </div>
            )}
          </Fragment>
        )
      )}
    </div>
  );
}

/**
 * Where a box's toolbar goes without covering the box's label (which sits just above the box): under the box;
 * near the page's foot, above the label; a box filling the page, inside it at its foot.
 */
function toolbarPlace(box: NormalizedBox, footAt = 0.85) {
  if (box.ymax <= footAt) return "top-full mt-2 left-0";
  if (box.ymin > 0.12) return "bottom-full mb-6 left-0";
  return "bottom-2 left-2";
}

/** A toolbar beside its box (`toolbarPlace`), taking the pointer. */
function ToolbarSlot({ box, children }: { box: NormalizedBox; children: ReactNode }) {
  return (
    <div
      className={cn(
        "pointer-events-auto absolute z-30 flex items-center gap-1 whitespace-nowrap rounded-md border border-border bg-popover p-1 shadow-md",
        toolbarPlace(box)
      )}
      onPointerDown={(event) => event.stopPropagation()}
    >
      {children}
    </div>
  );
}

/** A box's label as a menu: the current one shown, any other picked from the layer's vocabulary. */
export function BoxLabelMenu<T extends string>({
  value,
  options,
  onChange,
  placeholder = "Label",
  disabled,
}: {
  value: T | null;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  placeholder?: string;
  disabled?: boolean;
}) {
  const current = options.find((option) => option.value === value);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <Button size="sm" variant="outline" className="h-7 gap-1 px-2 text-xs">
          <Tag className="h-3.5 w-3.5" />
          {current?.label ?? placeholder}
          <ChevronDown className="h-3.5 w-3.5 opacity-60" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-72 overflow-y-auto">
        <DropdownMenuRadioGroup value={value ?? ""} onValueChange={(next) => onChange(next as T)}>
          {options.map((option) => (
            <DropdownMenuRadioItem key={option.value} value={option.value} className="text-xs">
              {option.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** An image shown whole, with box layers (`children`) on a wrapper the image's displayed size so boxes line up. */
export function BoxedImage({
  src,
  alt,
  imageClassName,
  children,
}: {
  src: string;
  alt: string;
  imageClassName?: string;
  children?: ReactNode;
}) {
  const { isLoaded, onLoad } = useImageLoaded(src);
  return (
    <div className="relative flex h-full w-full items-center justify-center">
      <div className="relative inline-block max-h-full max-w-full">
        {/* eslint-disable-next-line @next/next/no-img-element -- API-served image the boxes are placed on */}
        <img src={src} alt={alt} onLoad={onLoad} className={cn("block max-w-full object-contain", imageClassName)} />
        {isLoaded && children}
      </div>
      {!isLoaded && <ImageLoading />}
    </div>
  );
}

const GAP = 12;

/**
 * Where a dialog about a box goes so it never covers the box: beside it on the side with room (right, left,
 * then below or above), kept on screen. Spread on `DialogContent`'s `style`, with `BESIDE_BOX_OVERLAY` so the
 * page isn't dimmed.
 */
export function besideBox(anchor: DOMRect | null, width: number): CSSProperties | undefined {
  if (!anchor) return undefined;
  const { innerWidth: screenWidth, innerHeight: screenHeight } = window;
  const fitted = Math.min(width, screenWidth - 2 * GAP);
  const top = Math.max(GAP, Math.min(anchor.top, screenHeight - GAP - 240));
  const common = { width: fitted, maxWidth: fitted, translate: "none", overflowY: "auto" } as const;
  if (screenWidth - anchor.right >= fitted + 2 * GAP)
    return { ...common, left: anchor.right + GAP, top, maxHeight: screenHeight - top - GAP };
  if (anchor.left >= fitted + 2 * GAP)
    return { ...common, left: anchor.left - GAP - fitted, top, maxHeight: screenHeight - top - GAP };
  const left = Math.max(GAP, Math.min(anchor.left, screenWidth - GAP - fitted));
  const below = screenHeight - anchor.bottom - 2 * GAP;
  const above = anchor.top - 2 * GAP;
  return below >= above
    ? { ...common, left, top: anchor.bottom + GAP, maxHeight: below }
    : { ...common, left, top: "auto", bottom: screenHeight - anchor.top + GAP, maxHeight: above };
}

/** The overlay of a dialog placed with `besideBox`: clear, so the box and its text stay readable. */
export const BESIDE_BOX_OVERLAY = "bg-transparent supports-backdrop-filter:backdrop-blur-none";
