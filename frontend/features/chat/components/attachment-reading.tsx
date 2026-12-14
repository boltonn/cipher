"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { cn } from "@/lib/utils";
import { Loader2 } from "lucide-react";
import { useAttachmentReading } from "../hooks/use-attachment-reading";
import { MAX_ATTACHMENT_BYTES } from "../lib/attachments";
import type { AttachmentReading } from "../types";

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const DATASET_HINT = "Added as a dataset instead, all of it is searchable, with its people, places and links found.";

interface Summary {
  text: string;
  detail: string;
  isProblem?: boolean;
}

function groupLabel(filetypeGroup: string): string {
  return filetypeGroup.charAt(0).toUpperCase() + filetypeGroup.slice(1);
}

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** One line on what the model will get from the file, and the longer story for its tooltip. */
function summarize(reading: AttachmentReading): Summary {
  const extra = [reading.note, reading.isDatasetSized ? DATASET_HINT : null].filter(Boolean).join(" ");
  const withExtra = (detail: string) => (extra ? `${detail} ${extra}` : detail);
  if (!reading.isReadable) {
    return reading.isDatasetSized
      ? { text: groupLabel(reading.filetypeGroup), detail: extra }
      : { text: "Can't be read", detail: reading.note ?? "Chat found no text or picture in it.", isProblem: true };
  }
  if (reading.scannedPageCount > 0) {
    return {
      text: plural(reading.scannedPageCount, "scanned page"),
      detail: withExtra("Its text is read by OCR, and a model that sees images gets the pages themselves (up to 10)."),
    };
  }
  if (reading.charCount > reading.charsUpFront) {
    return {
      text: `${compact.format(reading.charCount)} chars · read in parts`,
      detail: withExtra(
        `The model gets the first ${compact.format(reading.charsUpFront)} characters with your message and reads ` +
          "on in parts when your question needs more."
      ),
    };
  }
  if (reading.filetypeGroup === "image") {
    return { text: "Image", detail: withExtra("A model that sees images gets the picture itself.") };
  }
  return { text: `${compact.format(reading.charCount)} characters`, detail: withExtra("The model reads all of it.") };
}

/** The chip's icon for a picked file: its filetype group's, once read. */
export function AttachmentIcon({ file }: { file: File }) {
  const { data: reading } = useAttachmentReading(file);
  return <FiletypeGroupIcon filetypeGroup={reading?.filetypeGroup} className="size-4" />;
}

/** Under a picked file's name: what chat will read from it, and an offer to add it as a dataset when it's better there. */
export function AttachmentReadingLine({ file, onAddAsDataset }: { file: File; onAddAsDataset: (file: File) => void }) {
  const { data: reading, isPending, isError } = useAttachmentReading(file);
  const isTooLarge = file.size > MAX_ATTACHMENT_BYTES;
  if (!isTooLarge && isPending) {
    return (
      <span className="flex items-center gap-1 text-[11px] text-foreground/50">
        <Loader2 className="size-3 animate-spin" aria-hidden="true" />
        Reading…
      </span>
    );
  }
  const summary: Summary = isTooLarge
    ? { text: "Over 15 MB", detail: `Too large to send with a chat message. ${DATASET_HINT}`, isProblem: true }
    : isError || !reading
      ? { text: "Couldn't check it", detail: "The server couldn't read this file. It's still sent.", isProblem: true }
      : summarize(reading);
  const offersDataset = isTooLarge || reading?.isDatasetSized;
  return (
    <span className="flex min-w-0 items-center gap-1 text-[11px] leading-tight">
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            className={cn(
              "truncate underline decoration-dotted underline-offset-2",
              summary.isProblem ? "text-destructive" : "text-foreground/50"
            )}
          >
            {summary.text}
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-64">{summary.detail}</TooltipContent>
      </Tooltip>
      {offersDataset && (
        <button
          type="button"
          onClick={() => onAddAsDataset(file)}
          className="shrink-0 text-primary hover:underline focus-visible:underline focus-visible:outline-hidden"
        >
          Add as dataset
        </button>
      )}
    </span>
  );
}
