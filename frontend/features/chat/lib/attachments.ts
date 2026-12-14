import type { FileUIPart } from "ai";
import type { AttachmentReading } from "../types";

/** Files chat reads: pictures, documents, tables and emails. They stay with the chat and are never added to a
 * dataset. Archives are accepted so their chip can offer to add them as a dataset instead. */
export const ATTACHMENT_ACCEPT =
  "image/*,.pdf,.doc,.docx,.odt,.rtf,.txt,.md,.csv,.tsv,.xls,.xlsx,.ods,.ppt,.pptx,.odp,.html,.htm,.xml,.json,.eml,.msg,.zip,.7z,.rar,.tar,.gz,.tgz,.mbox,.pst";

/** Each file travels inline with every later message of the chat, so keep them modest (the backend's limit too). */
export const MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024;

/** What a browser leaves blank or vague, by extension. The backend types files itself; this is only a hint. */
const MEDIA_TYPES: Record<string, string> = {
  eml: "message/rfc822",
  msg: "application/vnd.ms-outlook",
  md: "text/markdown",
  csv: "text/csv",
  tsv: "text/tab-separated-values",
  json: "application/json",
};

export function mediaTypeOf(file: File): string {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  return MEDIA_TYPES[extension] ?? (file.type || "application/octet-stream");
}

/** The React Query key of a picked file's reading. */
export function attachmentKey(file: File, model: string) {
  return ["chat", "attachment-reading", file.name, file.size, file.lastModified, model] as const;
}

/** What a sent file part carries for its card in the conversation (from its reading). */
export interface SentAttachment {
  filetype: string;
  filetypeGroup: string;
  size: number;
  pageCount: number | null;
  charCount: number;
}

export function sentAttachmentOf(part: FileUIPart): SentAttachment | undefined {
  const cipher = part.providerMetadata?.cipher as Partial<SentAttachment> | undefined;
  return cipher?.filetypeGroup ? (cipher as SentAttachment) : undefined;
}

function base64Of(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

/** Whether a picked file can go with the message: small enough, and something chat can read. */
export function canAttach(file: File, reading: AttachmentReading | undefined): boolean {
  return file.size <= MAX_ATTACHMENT_BYTES && reading?.isReadable !== false;
}

/**
 * The files chat can read as AI SDK file parts (data URLs), with the file name for the agent and the filetype for
 * the chip, and the names of the files left out (too large, or nothing chat can read).
 */
export async function toFileParts(
  files: File[],
  readingOf: (file: File) => AttachmentReading | undefined
): Promise<{ parts: FileUIPart[]; leftOut: string[] }> {
  const kept = files.filter((file) => canAttach(file, readingOf(file)));
  const parts = await Promise.all(
    kept.map(async (file): Promise<FileUIPart> => {
      const mediaType = mediaTypeOf(file);
      const reading = readingOf(file);
      return {
        type: "file",
        mediaType,
        filename: file.name,
        url: `data:${mediaType};base64,${await base64Of(file)}`,
        providerMetadata: {
          // pydantic-ai's Vercel adapter restores this as the file's name on the backend.
          pydantic_ai: { identifier: file.name },
          ...(reading && {
            cipher: {
              filetype: reading.filetype,
              filetypeGroup: reading.filetypeGroup,
              size: file.size,
              pageCount: reading.pageCount,
              charCount: reading.charCount,
            } satisfies SentAttachment,
          }),
        },
      };
    })
  );
  return { parts, leftOut: files.filter((file) => !kept.includes(file)).map((file) => file.name) };
}
