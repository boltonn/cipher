import AIAttachment from "@/components/kokonutui/ai-attachment";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import type { FileUIPart } from "ai";
import { sentAttachmentOf } from "../lib/attachments";

/** Characters to a page, to draw pages for a file that has none of its own (a Word file, a table). */
const CHARS_PER_PAGE = 3_000;

/** Bytes of a data URL's payload, for a file sent before its size was recorded. */
function sizeOf(url: string): number {
  return Math.round(((url.length - url.indexOf(",") - 1) * 3) / 4);
}

interface MessageAttachmentsProps {
  files: FileUIPart[];
  /** The message was just sent and the assistant is reading its files. */
  isReading?: boolean;
}

/** The files sent with an analyst's message: pictures as thumbnails, documents as Kokonut's AI Attachment card. */
export function MessageAttachments({ files, isReading = false }: MessageAttachmentsProps) {
  const images = files.filter((file) => file.mediaType.startsWith("image/"));
  const documents = files.filter((file) => !file.mediaType.startsWith("image/"));
  return (
    <div className="flex flex-col items-end gap-3" aria-label="Attached files">
      {documents.map((file, i) => {
        const sent = sentAttachmentOf(file);
        const name = file.filename ?? `Attachment ${i + 1}`;
        const pages = sent?.pageCount ?? Math.max(1, Math.ceil((sent?.charCount ?? 0) / CHARS_PER_PAGE));
        return (
          <AIAttachment
            key={`${name}-${i}`}
            className="max-w-sm"
            file={{
              name,
              size: sent?.size ?? sizeOf(file.url),
              pages,
              badge: sent?.filetype ?? name.split(".").pop(),
            }}
            status={isReading ? "reading" : "done"}
            answer={[]}
          />
        );
      })}
      {images.length > 0 && (
        <ul className="flex flex-wrap justify-end gap-2">
          {images.map((file, i) => (
            <li
              key={`${file.filename}-${i}`}
              className="flex h-11 max-w-52 items-center gap-2 rounded-xl bg-foreground/[0.03] py-1 pr-2.5 pl-1 ring-1 ring-border"
            >
              <span className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-md bg-foreground/5">
                {/* eslint-disable-next-line @next/next/no-img-element -- inline data URL, nothing to optimise */}
                <img alt="" className="size-full object-cover" height={36} src={file.url} width={36} />
              </span>
              <span className="min-w-0 flex-1 leading-tight">
                <span className="block truncate text-foreground text-xs">{file.filename ?? "Image"}</span>
                <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
                  <FiletypeGroupIcon filetypeGroup="image" className="size-3" />
                  Image · this chat only
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
