"use client";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { facesService } from "@/features/faces/api";
import { useSetFaceRepresentative } from "@/features/faces/hooks/use-set-representative";
import { FacePublic, FaceRepresentativeSuggestions } from "@/features/faces/types";
import { PersonExampleUploadButton } from "@/features/persons/components/person-example-upload-button";
import { cn } from "@/lib/utils";
import { ChevronLeft, ChevronRight, ImagePlus, Loader2, Maximize2, Plus, Sparkles, Star, X } from "lucide-react";
import { useEffect, useState } from "react";

const MAX_EXAMPLES = 10;
const HERO_HEIGHT = 260;
const HERO_WIDTH = 220;
/** Crop resolution for the hero: sharp at 2x pixel density. The original is one click away. */
const HERO_CROP_PX = 640;
const THUMB_SIZE = 80;

interface PersonExamplesGalleryProps {
  personId: string;
  faces: FacePublic[];
  /** Verified faces the backend suggests adding (amber), shown after the reference photos. */
  suggestions?: FaceRepresentativeSuggestions;
  isPending?: boolean;
}

export function PersonExamplesGallery({ personId, faces, suggestions, isPending }: PersonExamplesGalleryProps) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const setRepresentative = useSetFaceRepresentative();

  const representativeIds = new Set(faces.map((face) => face.id));
  const suggested = (suggestions?.faces ?? []).filter((face) => !representativeIds.has(face.id));
  const suggestedPrimaryId = suggestions?.primaryFaceId ?? undefined;
  const items = [...faces, ...suggested];

  // Clamp as a derived value instead of correcting state in an effect --
  // `items` can shrink/grow (add/delete example) out from under a stale index.
  const safeIndex = items.length > 0 ? Math.min(selectedIndex, items.length - 1) : 0;
  const isSuggestedSelected = safeIndex >= faces.length;
  // Arrows stay within the selected group: reference photos never step into suggestions (or back).
  const groupStart = isSuggestedSelected ? faces.length : 0;
  const groupSize = isSuggestedSelected ? suggested.length : faces.length;
  const step = (delta: number) =>
    setSelectedIndex(groupStart + ((safeIndex - groupStart + delta + groupSize) % groupSize));

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (groupSize <= 1) return;
      if (e.key === "ArrowRight") setSelectedIndex(groupStart + ((safeIndex - groupStart + 1) % groupSize));
      if (e.key === "ArrowLeft") setSelectedIndex(groupStart + ((safeIndex - groupStart - 1 + groupSize) % groupSize));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [groupStart, groupSize, safeIndex]);

  const selected = items[safeIndex] as FacePublic | undefined;
  const isSuggestedPrimary = !!selected && selected.id === suggestedPrimaryId;
  const atCap = faces.length >= MAX_EXAMPLES;

  if (isPending) {
    return <Loader2 size={16} className="animate-spin text-muted-foreground" />;
  }

  return (
    <div className="flex items-start gap-3">
      {/* Thumbnail rail -- vertical only. The extra pr-4 reserves room for
          the vertical scrollbar (when present) so it doesn't eat into the
          fixed-width thumbnails and clip them; overflow-x-hidden is a
          backstop against any residual horizontal scrollbar. */}
      <div
        className="flex flex-col gap-2 pr-4 overflow-y-auto overflow-x-hidden shrink-0"
        style={{ width: THUMB_SIZE + 16, maxHeight: HERO_HEIGHT }}
      >
        {faces.map((face, i) => (
          <button
            key={face.id}
            type="button"
            onClick={() => setSelectedIndex(i)}
            style={{
              width: THUMB_SIZE,
              height: THUMB_SIZE,
              backgroundImage: `url(${facesService.getFaceThumbnailUrl(face.id)})`,
            }}
            className={cn(
              "relative rounded-lg overflow-hidden shrink-0 border-2 bg-muted transition-all bg-cover bg-center",
              i === safeIndex
                ? "border-annotation shadow-[0_0_12px_rgba(245,158,11,0.4)]"
                : "border-border hover:border-foreground/30"
            )}
          >
            {face.isPrimary && (
              <span className="absolute bottom-1 right-1 h-4 w-4 rounded-full bg-annotation flex items-center justify-center ring-1 ring-black/50">
                <Star size={9} className="text-black" fill="black" />
              </span>
            )}
            {face.id === suggestedPrimaryId && <SuggestedPrimaryDot />}
          </button>
        ))}

        {suggested.length > 0 && (
          <span className="flex items-center gap-1 text-[11px] font-medium text-annotation">
            <Sparkles size={11} />
            Suggested
          </span>
        )}
        {suggested.map((face, i) => (
          <button
            key={face.id}
            type="button"
            aria-label={face.id === suggestedPrimaryId ? "Suggested primary photo" : "Suggested reference photo"}
            onClick={() => setSelectedIndex(faces.length + i)}
            style={{
              width: THUMB_SIZE,
              height: THUMB_SIZE,
              backgroundImage: `url(${facesService.getFaceThumbnailUrl(face.id)})`,
            }}
            className={cn(
              "relative rounded-lg overflow-hidden shrink-0 border-2 border-dashed bg-muted transition-all bg-cover bg-center",
              faces.length + i === safeIndex ? "border-annotation" : "border-annotation/50 hover:border-annotation"
            )}
          >
            {face.id === suggestedPrimaryId && <SuggestedPrimaryDot />}
          </button>
        ))}

        <PersonExampleUploadButton
          personId={personId}
          atCap={atCap}
          style={{ width: THUMB_SIZE, height: THUMB_SIZE }}
          busyIcon={<Loader2 size={18} className="animate-spin" />}
          className="rounded-lg border-2 border-dashed border-border hover:border-annotation/50 flex items-center justify-center text-muted-foreground hover:text-annotation transition-colors shrink-0 disabled:opacity-30 disabled:pointer-events-none"
        >
          <ImagePlus size={20} />
        </PersonExampleUploadButton>
      </div>

      {/* Big preview -- fixed size regardless of which face is selected;
          the face crop covers it (any mismatch trims the padding) */}
      <div
        className={cn(
          "relative rounded-xl overflow-hidden group/hero shrink-0",
          selected ? "bg-black" : "bg-muted/40",
          selected && isSuggestedSelected && "border-2 border-dashed border-annotation"
        )}
        style={{ height: HERO_HEIGHT, width: HERO_WIDTH }}
      >
        {selected ? (
          <>
            <div
              className="absolute inset-0 bg-cover bg-center"
              style={{
                backgroundImage: `url(${facesService.getFaceThumbnailUrl(selected.id, HERO_CROP_PX)})`,
              }}
            />
            <a
              href={facesService.getFaceViewUrl(selected.id)}
              target="_blank"
              rel="noreferrer"
              className="absolute bottom-2.5 right-2.5 flex h-7 items-center gap-1 rounded-full border border-border bg-black/60 px-2.5 text-[11px] text-white opacity-0 transition-opacity hover:text-annotation group-hover/hero:opacity-100"
            >
              <Maximize2 size={11} />
              Full photo
            </a>
            {(isSuggestedSelected || isSuggestedPrimary) && (
              <span className="absolute bottom-2.5 left-2.5 flex h-7 items-center gap-1 rounded-full border border-annotation/40 bg-black/60 px-2.5 text-[11px] text-annotation">
                <Sparkles size={11} />
                {isSuggestedPrimary ? "Suggested primary" : "Suggested"}
              </span>
            )}
            <div className="absolute inset-0 flex items-center justify-between px-2 pointer-events-none">
              <Button
                variant="ghost"
                size="icon"
                onClick={() => step(-1)}
                disabled={groupSize <= 1}
                className="h-9 w-9 rounded-full bg-black/40 border border-border text-white pointer-events-auto opacity-0 group-hover/hero:opacity-100 transition-all disabled:opacity-0 hover:bg-annotation/20 hover:text-annotation hover:border-annotation/50"
              >
                <ChevronLeft className="h-5 w-5" strokeWidth={1.5} />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => step(1)}
                disabled={groupSize <= 1}
                className="h-9 w-9 rounded-full bg-black/40 border border-border text-white pointer-events-auto opacity-0 group-hover/hero:opacity-100 transition-all disabled:opacity-0 hover:bg-annotation/20 hover:text-annotation hover:border-annotation/50"
              >
                <ChevronRight className="h-5 w-5" strokeWidth={1.5} />
              </Button>
            </div>

            <TooltipProvider>
              {selected.isPrimary ? (
                <Tooltip delayDuration={200}>
                  <TooltipTrigger asChild>
                    <span className="absolute top-2.5 left-2.5 h-7 w-7 flex items-center justify-center rounded-full bg-black/60 border border-annotation/30 text-annotation">
                      <Star size={13} fill="currentColor" />
                    </span>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-[11px]">
                    Primary photo
                  </TooltipContent>
                </Tooltip>
              ) : (
                <Tooltip delayDuration={200}>
                  <TooltipTrigger asChild>
                    <Button
                      size="icon"
                      onClick={() =>
                        setRepresentative.mutate({
                          id: selected.id,
                          data: { isRepresentative: true, isPrimary: true },
                        })
                      }
                      disabled={setRepresentative.isPending || (isSuggestedSelected && atCap)}
                      className={cn(
                        "absolute top-2.5 left-2.5 h-7 w-7 rounded-full bg-black/60 border hover:bg-annotation/20 hover:text-annotation hover:border-annotation/40",
                        isSuggestedPrimary ? "border-annotation text-annotation" : "border-border text-white"
                      )}
                    >
                      <Star size={13} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-[11px]">
                    {isSuggestedPrimary ? "Suggested primary photo: set as primary" : "Set as primary photo"}
                  </TooltipContent>
                </Tooltip>
              )}

              {isSuggestedSelected ? (
                <Tooltip delayDuration={200}>
                  <TooltipTrigger asChild>
                    <Button
                      size="sm"
                      onClick={() =>
                        setRepresentative.mutate({
                          id: selected.id,
                          data: { isRepresentative: true, isPrimary: false },
                        })
                      }
                      disabled={setRepresentative.isPending || atCap}
                      className="absolute top-2.5 right-2.5 h-7 gap-1 rounded-full bg-black/60 border border-annotation/50 px-2.5 text-[11px] text-annotation hover:bg-annotation/20"
                    >
                      <Plus size={12} />
                      Add
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-[11px]">
                    {atCap ? `At most ${MAX_EXAMPLES} reference photos` : "Add as reference photo"}
                  </TooltipContent>
                </Tooltip>
              ) : (
                <Tooltip delayDuration={200}>
                  <TooltipTrigger asChild>
                    <Button
                      size="icon"
                      onClick={() =>
                        setRepresentative.mutate({
                          id: selected.id,
                          data: { isRepresentative: false, isPrimary: false },
                        })
                      }
                      disabled={setRepresentative.isPending}
                      className="absolute top-2.5 right-2.5 h-7 w-7 rounded-full bg-black/60 border border-border text-white hover:bg-destructive/20 hover:text-destructive hover:border-destructive/40"
                    >
                      <X size={13} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-[11px]">
                    Remove reference photo
                  </TooltipContent>
                </Tooltip>
              )}
            </TooltipProvider>
          </>
        ) : (
          <PersonExampleUploadButton
            personId={personId}
            atCap={atCap}
            className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-muted-foreground hover:text-annotation transition-colors border-2 border-dashed border-border hover:border-annotation/40 rounded-xl disabled:opacity-30"
          >
            <ImagePlus size={28} />
            <span className="text-xs text-center px-2">Add photo</span>
          </PersonExampleUploadButton>
        )}
      </div>
    </div>
  );
}

/** Marks the face the backend suggests as a better primary photo. */
function SuggestedPrimaryDot() {
  return (
    <span className="absolute bottom-1 right-1 h-4 w-4 rounded-full bg-black/70 border border-annotation flex items-center justify-center">
      <Sparkles size={9} className="text-annotation" />
    </span>
  );
}
