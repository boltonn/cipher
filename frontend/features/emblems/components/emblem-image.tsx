"use client";

import { emblemsService } from "@/features/emblems/api";
import type { Emblem } from "@/features/emblems/types";
import { FileViewerDialog } from "@/features/files/components/file-viewer-dialog";
import { useFile } from "@/features/files/api";
import { useImageFiles } from "@/features/images/api";
import { cn } from "@/lib/utils";

/** Just the emblem (its crop, or the whole logo file), resized, on a plain backdrop. */
export function EmblemImage({
  emblem,
  onOpen,
  className,
  isDimmed = false,
}: {
  emblem: Pick<Emblem, "id"> & Partial<Pick<Emblem, "dateUpdated">>;
  /** Open the file the emblem was found in. */
  onOpen?: () => void;
  className?: string;
  isDimmed?: boolean;
}) {
  const image = (
    // eslint-disable-next-line @next/next/no-img-element -- authenticated API image, already resized server-side
    <img
      src={emblemsService.getThumbnailUrl(emblem.id, undefined, emblem.dateUpdated)}
      alt=""
      loading="lazy"
      className={cn("h-full w-full object-contain p-2", isDimmed && "opacity-50 grayscale")}
    />
  );
  const frame = cn("flex aspect-square items-center justify-center overflow-hidden bg-background", className);
  if (!onOpen) return <div className={frame}>{image}</div>;
  return (
    <button type="button" onClick={onOpen} aria-label="Open the file it was found in" className={frame}>
      {image}
    </button>
  );
}

/** The app's file viewer over the file an emblem was found in (its `fileId`, else any file holding the image). */
export function EmblemFileViewer({ emblem, onClose }: { emblem: Emblem | null; onClose: () => void }) {
  const { data: file } = useFile(emblem?.fileId ?? undefined);
  const { data: imageFiles } = useImageFiles(emblem && !emblem.fileId ? emblem.imageId : undefined);
  const shown = file ?? imageFiles?.[0];
  return (
    <FileViewerDialog
      file={emblem && shown ? { ...shown, type: "file" } : null}
      isOpen={!!emblem}
      focusEmblemId={emblem?.id}
      onOpenChange={(open) => !open && onClose()}
    />
  );
}
