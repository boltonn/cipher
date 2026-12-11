/** Mirrors `cipher.schemas.content.translation`. */

export type TranslationIssue = "formattingLost" | "tooShort" | "tooLong" | "identifierChanged" | "wrongLanguage";

export interface Translation {
  id: string;
  sourceLanguage: string | null;
  targetLanguage: string;
  textTranslated: string;
  /** The model's output, kept once an analyst corrects `textTranslated`. */
  textMachine: string | null;
  model: string;
  issues: TranslationIssue[];
  isCorrected: boolean;
  correctedBy: string | null;
}

export interface TranslatedSegment {
  /** Offsets in the file's extracted text. */
  startOffset: number;
  endOffset: number;
  text: string;
  language: string | null;
  needsTranslation: boolean;
  translation: Translation | null;
}

export interface ChunkTranslation {
  chunkId: string;
  language: string | null;
  textTranslated: string;
  segments: TranslatedSegment[];
}

export interface FileTranslation {
  fileId: string;
  targetLanguage: string;
  textTranslated: string;
  segments: TranslatedSegment[];
  missingCount: number;
}

export interface TranslationReviewItem {
  textSource: string;
  /** Search chunks holding this passage; one correction fixes them all. */
  chunkCount: number;
  translation: Translation;
}

export interface TranslationReviewPage {
  total: number;
  page: number;
  limit: number;
  data: TranslationReviewItem[];
}

export const ISSUE_LABELS: Record<TranslationIssue, string> = {
  formattingLost: "Formatting may not match the original",
  tooShort: "May be missing sentences",
  tooLong: "May contain added text",
  identifierChanged: "A link, address or code may differ from the original",
  wrongLanguage: "Not fully translated",
};

/** An email's rendered body in English (`POST /files/{id}/translation/email`). */
/** Which page of a PDF a passage is on (`/files/{id}/translation/page`). */
export interface FilePage {
  page: number;
  pageCount: number;
}

export interface TranslatedEmailBody {
  fileId: string;
  html: string | null;
}
