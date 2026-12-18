"use client";

import { BoxTurnContext } from "@/components/box-layer";
import { ImageLoading } from "@/components/image-loading";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { useContainRect } from "@/features/faces/hooks/use-contain-rect";
import { FaceBoundingBox, FaceLandmark } from "@/features/faces/types";
import { cn } from "@/lib/utils";
import { Search } from "lucide-react";
import Image from "next/image";
import { type ReactNode, useState } from "react";

export interface OverlayBox {
  bbox: FaceBoundingBox;
  landmarks?: FaceLandmark[];
  isSelected?: boolean;
  label?: string;
  onClick?: () => void;
  /** Runs a "find faces similar to this one" search; renders a hover handle on the box. */
  onFindSimilar?: () => void;
  /** Identity shown on hover, e.g. "Jane Doe · matched" / "Jane Doe · potential match". */
  matchLabel?: string;
}

interface FaceImageWithOverlayProps {
  src: string;
  /** A small, likely cached version shown (blurred) until `src` arrives. */
  placeholderSrc?: string;
  alt: string;
  boxes: OverlayBox[];
  className?: string;
  imageClassName?: string;
  /** More box layers (text regions, plates), placed over the image itself. */
  children?: ReactNode;
  /** Degrees (0, 90, 180, 270) to show the image turned clockwise; its boxes turn with it. */
  turn?: number;
}

/**
 * Renders an image with bounding-box/landmark overlays positioned against
 * the actual rendered (object-contain) image area, not the container --
 * the container may be letterboxed and not share the image's aspect ratio.
 */
export function FaceImageWithOverlay({
  src,
  placeholderSrc,
  alt,
  boxes,
  className,
  imageClassName,
  children,
  turn = 0,
}: FaceImageWithOverlayProps) {
  // Keyed by src: a new image is loading until its own size is known (no stale boxes or blank panel).
  const [loaded, setLoaded] = useState<{ src: string; width: number; height: number } | null>(null);
  const naturalSize = loaded?.src === src ? loaded : null;
  const isSideways = turn % 180 !== 0;
  const shownSize = naturalSize && isSideways ? { width: naturalSize.height, height: naturalSize.width } : naturalSize;
  const { containerRef, rect } = useContainRect(shownSize);
  // The image and its boxes share one stage, sized like the upright image and turned as a whole to fill `rect`.
  const stage = rect && {
    width: isSideways ? rect.height : rect.width,
    height: isSideways ? rect.width : rect.height,
  };

  return (
    <TooltipProvider delayDuration={200}>
      <div ref={containerRef} className={cn("relative w-full h-full", className)}>
        {!naturalSize && placeholderSrc && (
          // eslint-disable-next-line @next/next/no-img-element -- API-served thumbnail shown while the full one loads
          <img src={placeholderSrc} alt="" className="absolute inset-0 size-full object-contain blur-[2px]" />
        )}
        <div
          className="absolute"
          style={
            rect && stage
              ? {
                  left: rect.left + (rect.width - stage.width) / 2,
                  top: rect.top + (rect.height - stage.height) / 2,
                  width: stage.width,
                  height: stage.height,
                  transform: turn ? `rotate(${turn}deg)` : undefined,
                }
              : { inset: 0 }
          }
        >
          <Image
            src={src}
            alt={alt}
            fill
            className={cn("object-contain", imageClassName)}
            loading="eager"
            unoptimized
            sizes="(max-width: 768px) 100vw, (max-width: 1200px) 50vw, 33vw"
            onLoad={(e) =>
              setLoaded({
                src,
                width: e.currentTarget.naturalWidth,
                height: e.currentTarget.naturalHeight,
              })
            }
          />
          {!naturalSize && <ImageLoading />}

          {rect &&
            boxes.map((box, i) => (
              <div key={i}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <div
                      role={box.onClick ? "button" : undefined}
                      tabIndex={box.onClick ? 0 : undefined}
                      onClick={box.onClick}
                      className={cn(
                        "group/box absolute border-2 shadow-[0_0_16px_rgba(245,158,11,0.5)] transition-colors",
                        box.isSelected
                          ? "border-emerald-400 shadow-[0_0_16px_rgba(52,211,153,0.6)]"
                          : "border-annotation",
                        box.onClick && "cursor-pointer hover:border-emerald-400"
                      )}
                      style={{
                        left: `${box.bbox.x * 100}%`,
                        top: `${box.bbox.y * 100}%`,
                        width: `${box.bbox.width * 100}%`,
                        height: `${box.bbox.height * 100}%`,
                      }}
                    >
                      {box.label && (
                        <span className="absolute -top-6 left-0 text-[11px] font-mono font-bold text-annotation bg-black/70 px-1.5 py-0.5 rounded whitespace-nowrap">
                          {box.label}
                        </span>
                      )}
                      {box.onFindSimilar && (
                        <button
                          type="button"
                          title="Find similar faces"
                          onClick={(e) => {
                            e.stopPropagation();
                            box.onFindSimilar!();
                          }}
                          className="absolute right-0 top-full mt-1 flex h-6 w-6 items-center justify-center rounded-md border border-annotation/50 bg-black/80 text-annotation opacity-0 transition-opacity group-hover/box:opacity-100 hover:bg-annotation/20"
                        >
                          <Search size={12} />
                        </button>
                      )}
                    </div>
                  </TooltipTrigger>
                  {box.matchLabel && (
                    <TooltipContent className="text-[11px] font-bold uppercase tracking-wide">
                      {box.matchLabel}
                    </TooltipContent>
                  )}
                </Tooltip>
                {box.landmarks?.map((lm, li) => (
                  <div
                    key={li}
                    className="absolute h-1.5 w-1.5 rounded-full bg-annotation shadow-[0_0_6px_rgba(245,158,11,0.9)] -translate-x-1/2 -translate-y-1/2 pointer-events-none"
                    style={{ left: `${lm.x * 100}%`, top: `${lm.y * 100}%` }}
                    title={lm.label}
                  />
                ))}
              </div>
            ))}
          {rect && children && (
            <div className="absolute inset-0">
              <BoxTurnContext value={turn}>{children}</BoxTurnContext>
            </div>
          )}
        </div>
      </div>
    </TooltipProvider>
  );
}
