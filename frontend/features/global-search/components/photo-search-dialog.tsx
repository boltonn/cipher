"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Image as ImageIcon, ScanFace, Sparkles } from "lucide-react";
import { useMemo } from "react";

interface PhotoSearchDialogProps {
  photo: File;
  onFindImages: () => void;
  onFindPerson: () => void;
  onAskAi: () => void;
  onClose: () => void;
}

/** A photo dropped on or pasted into the search box: what to do with it. */
export function PhotoSearchDialog({ photo, onFindImages, onFindPerson, onAskAi, onClose }: PhotoSearchDialogProps) {
  const previewUrl = useMemo(() => URL.createObjectURL(photo), [photo]);
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Search with this photo</DialogTitle>
          <DialogDescription className="truncate">{photo.name}</DialogDescription>
        </DialogHeader>
        {/* eslint-disable-next-line @next/next/no-img-element -- a local file, not a static asset */}
        <img
          src={previewUrl}
          alt="The photo to search with"
          className="mx-auto max-h-64 rounded-lg border border-border object-contain"
        />
        <div className="grid grid-cols-3 gap-2">
          <Button variant="outline" onClick={onFindImages}>
            <ImageIcon className="size-4" /> Similar images
          </Button>
          <Button variant="outline" onClick={onFindPerson}>
            <ScanFace className="size-4" /> Same person
          </Button>
          <Button variant="outline" onClick={onAskAi}>
            <Sparkles className="size-4 text-annotation" /> Ask AI
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
