"use client";

import { FileViewerDialog } from "@/features/files/components/file-viewer-dialog";
import type { FacePublic } from "@/features/faces/types";
import { useImageFiles } from "../api";

interface ImageViewerDialogProps {
  /** Content id (sha256) of the image -- grids pass their row's id, faces pass `face.imageId`. */
  imageId: string | undefined;
  /** Face to pre-select in the triage sidebar. */
  focusFaceId?: string;
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  onNext: () => void;
  onPrev: () => void;
  hasMore: boolean;
  hasPrev: boolean;
  /** Run a "find similar faces" search; defaults to navigating to /faces?similar=<id>. */
  onFindSimilarFace?: (faceId: string) => void;
  onCreatePersonFromFace?: (face: FacePublic) => void;
}

/**
 * Opens an image (keyed by content) in the one file viewer -- the same preview, OCR text, faces,
 * tags and comments as from anywhere else -- showing the first file the picture was found as.
 */
export function ImageViewerDialog({ imageId, hasMore, ...props }: ImageViewerDialogProps) {
  const { data: files } = useImageFiles(imageId);
  const file = files?.[0];
  return <FileViewerDialog file={file ? { ...file, type: "file" } : null} hasNext={hasMore} {...props} />;
}
