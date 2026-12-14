"use client";

import { useImageLoaded } from "@/components/image-loading";
import { Skeleton } from "@/components/ui/skeleton";
import { IMAGE_SIZE, imagesService } from "@/features/images/api";
import { cn } from "@/lib/utils";
import { ImageOff } from "lucide-react";
import { useState } from "react";

/** A square image tile that opens similar images; an image that won't load shows a quiet placeholder. */
export function ImageThumb({ imageId, onOpen }: { imageId: string; onOpen: () => void }) {
  const [failed, setFailed] = useState(false);
  const src = imagesService.getImageUrl(imageId, IMAGE_SIZE.thumbnail);
  const { isLoaded, onLoad } = useImageLoaded(src);
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label="Find similar images"
      className="grid aspect-square place-items-center overflow-hidden rounded-md border border-border bg-muted"
    >
      {failed ? (
        <ImageOff className="size-4 text-muted-foreground" />
      ) : (
        <>
          {!isLoaded && <Skeleton className="col-start-1 row-start-1 size-full rounded-none" />}
          {/* eslint-disable-next-line @next/next/no-img-element -- API-served thumbnails, not static assets */}
          <img
            src={src}
            alt=""
            loading="lazy"
            onLoad={onLoad}
            onError={() => setFailed(true)}
            className={cn(
              "col-start-1 row-start-1 size-full object-cover transition-transform hover:scale-105",
              !isLoaded && "opacity-0"
            )}
          />
        </>
      )}
    </button>
  );
}
