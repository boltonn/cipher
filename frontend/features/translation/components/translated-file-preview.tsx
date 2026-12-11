"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FileViewerContent } from "@/features/files/components/file-viewer-content";
import type { FileBrowserItem } from "@/features/files/types";
import { humanErrorMessage } from "@/lib/api-client";
import type { AxiosError } from "axios";
import { AlertTriangle, ChevronLeft, ChevronRight, Download, Info, Loader2 } from "lucide-react";
import { useState } from "react";
import { translationService, useTranslatedFile, useTranslatedFilePage } from "../api";
import { MachineTranslationLabel } from "./machine-translation-label";
import { TranslatedEmail } from "./translated-email";
import { TranslatedFileText } from "./translated-file-text";

/** Formats the server can hand back in English with their layout (see `pyparse.layout`). */
const DOCUMENTS = new Set(["docx", "pdf", "pptx", "xlsx"]);
const IMAGES = new Set(["bmp", "gif", "jpeg", "png", "tiff", "webp"]);

interface TranslatedFilePreviewProps {
  file: FileBrowserItem;
  /** Whether the file is an email with an HTML body (shown as sent, in English). */
  hasEmailHtml: boolean;
  /** Where the hit is: a PDF opens on its page, and the text view scrolls to it. */
  focusOffset?: number;
}

/**
 * The file as it looks, in English: an email as sent, a PDF / Word / PowerPoint / Excel file or an image
 * with its text replaced in place. A PDF is shown (and so translated) a page at a time, opening on the
 * hit's page with the next one prepared; Download builds every page. Formats with no such version, and
 * images OCR gave no positions for, show the English text instead.
 */
export function TranslatedFilePreview({ file, hasEmailHtml, focusOffset }: TranslatedFilePreviewProps) {
  const fileId = file.id!;
  const canBuild = (DOCUMENTS.has(file.filetype) || IMAGES.has(file.filetype)) && !hasEmailHtml;
  const isPdf = file.filetype === "pdf";
  const located = useTranslatedFilePage(fileId, focusOffset ?? 0, canBuild && isPdf);
  // A page the analyst moved to, kept only while the same hit is open (a new hit opens on its own page).
  const hitKey = `${fileId}:${focusOffset ?? 0}`;
  const [moved, setMoved] = useState<{ hitKey: string; page: number } | null>(null);
  const pageCount = located.data?.pageCount;
  const page = located.data ? (moved?.hitKey === hitKey ? moved.page : located.data.page) : undefined;
  const ready = canBuild && (!isPdf || !located.isPending);
  const { data: url, isPending, error } = useTranslatedFile(fileId, ready, page);
  const hasNext = page != null && pageCount != null && page < pageCount;
  useTranslatedFile(fileId, ready && !!url && hasNext, hasNext ? page + 1 : undefined);
  const goTo = (next: number) => setMoved({ hitKey, page: next });

  if (hasEmailHtml) return <TranslatedEmail fileId={fileId} view="preview" />;
  if (!canBuild || (error as AxiosError | null)?.response?.status === 422) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <p className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted-foreground">
          <Info className="h-3.5 w-3.5 shrink-0" />
          {canBuild
            ? "Where this file's text sits wasn't recorded (read with jina-ocr), so here is its text in English."
            : "This format has no English version of the file itself; here is its text in English."}
        </p>
        <div className="min-h-0 flex-1 overflow-auto">
          <TranslatedFileText fileId={fileId} filetype={file.filetype} focusOffset={focusOffset} />
        </div>
      </div>
    );
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted-foreground">
        <MachineTranslationLabel />
        <span>The file as it looks, its text in English</span>
        <div className="ml-auto flex items-center gap-1">
          {page != null && pageCount != null && (
            <div className="mr-1 flex items-center gap-0.5">
              <Button
                size="icon"
                variant="ghost"
                className="h-7 w-7"
                disabled={page <= 1}
                onClick={() => goTo(page - 1)}
                title="Previous page"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </Button>
              <span className="px-1 tabular-nums">
                Page {page} of {pageCount}
              </span>
              <Button
                size="icon"
                variant="ghost"
                className="h-7 w-7"
                disabled={!hasNext}
                onClick={() => goTo(page + 1)}
                title="Next page"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}
          <Button asChild size="sm" variant="outline" className="h-7 text-xs">
            <a
              href={translationService.downloadUrl(fileId)}
              download
              title={page != null ? "The whole file in English (translates every page)" : undefined}
            >
              <Download className="h-3.5 w-3.5" /> Download
            </a>
          </Button>
        </div>
      </div>
      <div className="relative min-h-0 flex-1 overflow-hidden bg-black">
        {!ready || isPending ? (
          <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            {page != null ? `Translating page ${page}…` : "Building the English version…"}
          </div>
        ) : error || !url ? (
          <Alert variant="destructive" className="m-4 w-auto">
            <AlertTriangle className="h-4 w-4" />
            <AlertDescription>{humanErrorMessage(error as AxiosError)}</AlertDescription>
          </Alert>
        ) : IMAGES.has(file.filetype) ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={url} alt={`${file.filename} in English`} className="h-full w-full object-contain" />
        ) : (
          <FileViewerContent
            file={file}
            fileUrl={url}
            textContent={undefined}
            isTextLoading={false}
            email={undefined}
            isEmailLoading={false}
            table={undefined}
            isTableLoading={false}
            sidebarFitsInline={false}
          />
        )}
      </div>
    </div>
  );
}
