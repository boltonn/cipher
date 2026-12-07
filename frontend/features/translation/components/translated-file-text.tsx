"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { humanErrorMessage } from "@/lib/api-client";
import { languageName } from "@/lib/languages";
import { cn } from "@/lib/utils";
import type { AxiosError } from "axios";
import { AlertTriangle, Download, Loader2 } from "lucide-react";
import { translationService, useFileTranslation } from "../api";
import type { TranslatedSegment } from "../types";
import { MachineTranslationLabel } from "./machine-translation-label";
import { TranslationEditor } from "./translation-editor";

/** Formats the server can hand back translated in their own layout (see `pyparse.layout`). */
const DOWNLOADABLE = new Set(["docx", "pdf", "pptx", "xlsx"]);

interface TranslatedFileTextProps {
  fileId: string;
  /** The file's filetype -- Word and PDF files offer the translated file itself. */
  filetype?: string;
  /** Scroll to the passage holding this offset (a selected search hit). */
  focusOffset?: number;
}

/** A file's extracted text in English: translated passages in the annotation colour, click one to see the original or fix it. */
export function TranslatedFileText({ fileId, filetype, focusOffset }: TranslatedFileTextProps) {
  const { data, isPending, error } = useFileTranslation(fileId, true);

  if (isPending) {
    return (
      <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Translating…
      </div>
    );
  }
  if (error || !data) {
    return (
      <Alert variant="destructive" className="m-4 w-auto">
        <AlertTriangle className="h-4 w-4" />
        <AlertDescription>{error ? humanErrorMessage(error as AxiosError) : "Couldn't translate this file."}</AlertDescription>
      </Alert>
    );
  }

  const translated = data.segments.filter((segment) => segment.translation);
  const models = [...new Set(translated.map((segment) => segment.translation!.model))];
  const sources = [...new Set(translated.map((segment) => segment.language).filter(Boolean))] as string[];
  const focus = focusOffset === undefined ? undefined : data.segments.find((s) => s.endOffset > focusOffset);

  return (
    <div className="mx-auto max-w-3xl p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {translated.length ? (
          <>
            <MachineTranslationLabel model={models.join(", ")} from={sources.map(languageName).join(", ")} />
            <span>
              {translated.length.toLocaleString()} of {data.segments.length.toLocaleString()} passages translated · click
              one to see the original or correct it
            </span>
          </>
        ) : (
          <span>Nothing in this file needs translating.</span>
        )}
        {translated.length > 0 && filetype && DOWNLOADABLE.has(filetype) && (
          <Button asChild size="sm" variant="outline" className="ml-auto h-7 text-xs">
            <a href={translationService.downloadUrl(fileId)} download>
              <Download className="h-3.5 w-3.5" /> {filetype.toUpperCase()} in English
            </a>
          </Button>
        )}
      </div>
      {data.segments.map((segment) => (
        <SegmentBlock
          key={segment.startOffset}
          segment={segment}
          isFocus={segment === focus}
        />
      ))}
    </div>
  );
}

function SegmentBlock({ segment, isFocus }: { segment: TranslatedSegment; isFocus: boolean }) {
  const scrollRef = isFocus ? (element: HTMLElement | null) => element?.scrollIntoView({ block: "center" }) : undefined;
  const translation = segment.translation;
  if (!translation) {
    return (
      <p ref={scrollRef} className="mb-3 whitespace-pre-wrap text-sm text-foreground/90">
        {segment.text}
      </p>
    );
  }
  return (
    <Popover>
      <PopoverTrigger asChild>
        <p
          ref={scrollRef}
          className={cn(
            "mb-3 cursor-pointer whitespace-pre-wrap rounded-sm border-l-2 pl-2.5 text-sm text-foreground hover:bg-annotation/5",
            translation.isCorrected ? "border-l-primary/50" : "border-l-annotation/50",
            isFocus && "bg-primary/10"
          )}
        >
          {translation.textTranslated}
          {translation.issues.length > 0 && (
            <AlertTriangle className="ml-1 inline h-3 w-3 text-annotation" aria-label="Check this translation" />
          )}
        </p>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[min(36rem,90vw)] p-3">
        <TranslationEditor
          textSource={segment.text}
          sourceLanguage={segment.language}
          translation={segment.translation!}
        />
      </PopoverContent>
    </Popover>
  );
}
