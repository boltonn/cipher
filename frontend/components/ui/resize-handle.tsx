"use client";

import { cn } from "@/lib/utils";
import { GripVertical } from "lucide-react";
import { useRef } from "react";

interface ResizeHandleProps {
  /** Current width of the panel to the handle's left, in px. */
  width: number;
  onWidthChange: (width: number) => void;
  minWidth: number;
  maxWidth: number;
  /** Width a double-click goes back to. */
  defaultWidth: number;
  className?: string;
}

const KEY_STEP = 32;

/** Vertical splitter between two side-by-side panels: drag (or arrow keys) to resize the left one. */
export function ResizeHandle({ width, onWidthChange, minWidth, maxWidth, defaultWidth, className }: ResizeHandleProps) {
  const dragStart = useRef<{ x: number; width: number } | null>(null);
  const clamp = (value: number) => Math.round(Math.min(maxWidth, Math.max(minWidth, value)));

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize panels"
      aria-valuenow={width}
      aria-valuemin={minWidth}
      aria-valuemax={maxWidth}
      tabIndex={0}
      title="Drag to resize · double-click to reset"
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        dragStart.current = { x: event.clientX, width };
      }}
      onPointerMove={(event) => {
        if (dragStart.current) onWidthChange(clamp(dragStart.current.width + event.clientX - dragStart.current.x));
      }}
      onPointerUp={() => (dragStart.current = null)}
      onPointerCancel={() => (dragStart.current = null)}
      onDoubleClick={() => onWidthChange(clamp(defaultWidth))}
      onKeyDown={(event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        onWidthChange(clamp(width + (event.key === "ArrowRight" ? KEY_STEP : -KEY_STEP)));
      }}
      className={cn(
        "group flex w-4 shrink-0 touch-none select-none items-center justify-center outline-hidden",
        className
      )}
    >
      <div className="flex h-12 w-3 items-center justify-center rounded-full border border-border bg-card text-muted-foreground shadow-sm transition-colors group-hover:border-primary/50 group-hover:text-primary group-focus-visible:ring-2 group-focus-visible:ring-ring">
        <GripVertical className="h-3.5 w-3.5" />
      </div>
    </div>
  );
}
