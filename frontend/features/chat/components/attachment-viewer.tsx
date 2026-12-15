"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { FileUIPart } from "ai";
import { Download } from "lucide-react";

export interface OpenAttachment {
  file: FileUIPart;
  number: number;
  /** A blob URL for a PDF (data URLs don't open in the browser's PDF viewer), with its #page. */
  pdfUrl?: string;
  page?: number;
}

/** A blob URL for an attached PDF, opened at `page`. */
export async function openAttachment(file: FileUIPart, number: number, page?: number): Promise<OpenAttachment> {
  if (file.mediaType !== "application/pdf") return { file, number, page };
  const blob = await (await fetch(file.url)).blob();
  return { file, number, page, pdfUrl: `${URL.createObjectURL(blob)}#page=${page ?? 1}` };
}

/** An attached file, shown from the bytes the chat already holds: PDFs at the cited page, pictures whole. */
export function AttachmentViewer({ open, onClose }: { open: OpenAttachment | null; onClose: () => void }) {
  const name = open?.file.filename ?? `Attachment ${open?.number}`;
  const close = () => {
    if (open?.pdfUrl) URL.revokeObjectURL(open.pdfUrl.split("#")[0]);
    onClose();
  };
  return (
    <Dialog open={open !== null} onOpenChange={(isOpen) => !isOpen && close()}>
      <DialogContent className="flex h-[85vh] flex-col border-border bg-card sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="truncate normal-case">{name}</DialogTitle>
          <DialogDescription className="text-xs">
            Attachment {open?.number}
            {open?.page ? ` · page ${open.page}` : ""} · this chat only
          </DialogDescription>
        </DialogHeader>
        {open?.pdfUrl ? (
          <iframe title={name} src={open.pdfUrl} className="min-h-0 flex-1 rounded-md border border-border" />
        ) : open?.file.mediaType.startsWith("image/") ? (
          // eslint-disable-next-line @next/next/no-img-element -- inline data URL, nothing to optimise
          <img alt={name} src={open.file.url} className="min-h-0 flex-1 rounded-md object-contain" />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
            The browser can&apos;t show this type of file.
            {open && (
              <Button asChild variant="outline" size="sm" className="gap-1.5">
                <a href={open.file.url} download={name}>
                  <Download className="size-3.5" />
                  Download {name}
                </a>
              </Button>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
