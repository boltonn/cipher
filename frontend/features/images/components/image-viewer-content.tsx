"use client";

import { ImageLoading, useImageLoaded } from "@/components/image-loading";
import { FaceImageWithOverlay, type OverlayBox } from "@/features/faces/components/face-image-overlay";
import { cn } from "@/lib/utils";
import { Maximize } from "lucide-react";
import Image from "next/image";
import { IMAGE_SIZE, imagesService } from "../api";
import type { ImagePublic, ImageSimilarityResult } from "../types";

interface ImageViewerContentProps {
  image: ImagePublic | ImageSimilarityResult;
  className?: string;
  /** When set, the photo is rendered with clickable face bounding-box overlays. */
  overlayBoxes?: OverlayBox[];
}

/**
 * The actual image render plus a lightweight EXIF chip strip -- shared between
 * the Images page's `ImageViewerDialog` and the generic file viewer's image
 * branch (`FileViewerContent`), so any file that's gone through the images
 * pipeline gets the same richer-than-a-bare-`<img>` treatment wherever it's
 * previewed, rather than each caller reimplementing it.
 */
export function ImageViewerContent({ image, className, overlayBoxes }: ImageViewerContentProps) {
  // A screen-sized JPEG over the grid's (already cached) thumbnail; the original only on "Full resolution".
  const src = imagesService.getImageUrl(image.id, IMAGE_SIZE.viewer);
  const placeholderSrc = imagesService.getImageUrl(image.id, IMAGE_SIZE.thumbnail);
  const { isLoaded, onLoad } = useImageLoaded(src);
  const chips = [
    [image.cameraMake, image.cameraModel].filter(Boolean).join(" ") || null,
    image.aperture ? `ƒ/${image.aperture}` : null,
    image.iso ? `ISO ${image.iso}` : null,
    image.focalLength ? `${image.focalLength}mm` : null,
    image.dateTaken ? new Date(image.dateTaken).toLocaleDateString() : null,
  ].filter((chip): chip is string => Boolean(chip));

  return (
    <div className={cn("relative flex-1 flex items-center justify-center p-8", className)}>
      {overlayBoxes ? (
        <FaceImageWithOverlay src={src} placeholderSrc={placeholderSrc} alt={image.id} boxes={overlayBoxes} />
      ) : (
        <>
          {!isLoaded && (
            // eslint-disable-next-line @next/next/no-img-element -- API-served thumbnail shown while the full one loads
            <img src={placeholderSrc} alt="" className="absolute inset-0 size-full object-contain blur-[2px]" />
          )}
          <Image
            src={src}
            alt={image.id}
            fill
            className="object-contain transition-opacity duration-300"
            loading="eager"
            unoptimized
            sizes="(max-width: 768px) 100vw, (max-width: 1200px) 50vw, 33vw"
            onLoad={onLoad}
          />
          {!isLoaded && <ImageLoading />}
        </>
      )}
      <a
        href={imagesService.getImageUrl(image.id)}
        target="_blank"
        rel="noopener noreferrer"
        className="absolute right-3 top-3 flex items-center gap-1 rounded border border-white/20 bg-black/60 px-2 py-1 text-[11px] text-white/80 backdrop-blur hover:border-white/40 hover:text-white"
        title="Open the original file at full resolution"
      >
        <Maximize size={12} /> Full resolution
      </a>
      {chips.length > 0 && (
        <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 flex-wrap justify-center gap-1.5 px-2">
          {chips.map((chip) => (
            <span
              key={chip}
              className="rounded border border-white/20 bg-black/60 px-2 py-1 font-mono text-[11px] text-indigo-200 backdrop-blur"
            >
              {chip}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
