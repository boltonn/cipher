// images-container-paginated.tsx
"use client";

import { Button } from "@/components/ui/button";
import { SlidersHorizontal } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type { PaginatedImagesResponse, PaginatedImageSimilarityResponse } from "../types";
import type { GridSelection } from "@/hooks/use-grid-selection";
import type { ImageAnnotation } from "../hooks/use-image-annotation";
import { ImageCard } from "./image-card";
import { ImageViewerDialog } from "./image-viewer-dialog";

interface ImagesContainerPaginatedProps {
  data: PaginatedImagesResponse | PaginatedImageSimilarityResponse | undefined;
  onSimilar: (id: string) => void;
  /** Enables multi-select checkboxes on the cards. */
  selection?: GridSelection;
  /** Annotate mode: card clicks label the annotation's tag instead of selecting / expanding. */
  annotation?: ImageAnnotation;
  /** Tags the grid is filtered to, so cards can show their rejected / predicted state. */
  reviewTags?: string[];
  /** Columns that fit the page (from `useFitPage`). */
  columns: number;
  isFullWidth?: boolean;
  onToggleFilters?: () => void;
}

export function ImagesContainerPaginated({
  data,
  onSimilar,
  selection,
  annotation,
  reviewTags,
  columns,
  isFullWidth,
  onToggleFilters,
}: ImagesContainerPaginatedProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  const images = data?.data ?? [];

  const handleNext = useCallback(() => {
    setSelectedIndex((prev) => (prev !== null && prev < images.length - 1 ? prev + 1 : prev));
  }, [images.length]);

  const handlePrev = useCallback(() => {
    setSelectedIndex((prev) => (prev !== null && prev > 0 ? prev - 1 : prev));
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight")
        setSelectedIndex((prev) => (prev !== null && prev < images.length - 1 ? prev + 1 : prev));
      if (e.key === "ArrowLeft") setSelectedIndex((prev) => (prev !== null && prev > 0 ? prev - 1 : prev));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [images.length]);

  if (images.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-40 border border-dashed border-border/50 rounded-3xl bg-muted/10">
        <p className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground mb-4">No Assets Resolved</p>
        {isFullWidth && (
          <Button
            variant="ghost"
            onClick={onToggleFilters}
            className="text-xs font-medium text-primary hover:bg-primary/5"
          >
            <SlidersHorizontal size={12} className="mr-2" /> Expand Filters
          </Button>
        )}
      </div>
    );
  }

  return (
    <>
      <div className="grid gap-6" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
        {images.map((image, index) => (
          <ImageCard
            key={image.id}
            image={image}
            onFindSimilar={onSimilar}
            onExpand={() => setSelectedIndex(index)}
            reviewTags={reviewTags}
            isSelected={!!selection?.selectedIds.has(image.id)}
            isSelectionActive={!!selection?.selectedIds.size}
            onToggleSelect={
              selection &&
              ((target, range) =>
                selection.toggle(
                  target.id,
                  images.map((i) => i.id),
                  range
                ))
            }
            annotation={
              annotation && {
                label: annotation.labelFor(image),
                isStaged: annotation.isStaged(image.id),
              }
            }
            onAnnotate={(target, range) => annotation?.cycle(target, images, range)}
          />
        ))}
      </div>

      {selectedIndex !== null && (
        <ImageViewerDialog
          imageId={images[selectedIndex].id}
          isOpen={selectedIndex !== null}
          onOpenChange={(open) => !open && setSelectedIndex(null)}
          onNext={handleNext}
          onPrev={handlePrev}
          hasMore={selectedIndex < images.length - 1}
          hasPrev={selectedIndex > 0}
        />
      )}
    </>
  );
}
