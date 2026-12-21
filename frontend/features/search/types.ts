// @/features/search/types.ts
import type { MentionProvenance } from "@/features/entities/types";
import { PaginatedResponse } from "@/types/common";

export type SearchFiletypeGroup = "document" | "email" | "image";

export const SEARCH_FILETYPE_GROUPS: SearchFiletypeGroup[] = ["document", "email", "image"];

export const isSearchFiletypeGroup = (group: string | null | undefined): group is SearchFiletypeGroup =>
  SEARCH_FILETYPE_GROUPS.includes(group as SearchFiletypeGroup);

export type SearchMode = "text" | "semantic" | "hybrid";

/** Where a file was found: loose, attached to or inline in an email, inside an archive or a document. */
export type FoundIn = "topLevel" | "emailAttachment" | "emailInline" | "archiveMember" | "inDocument";

/** The found-in choices, in filter order (text search and image search). */
export const FOUND_IN_OPTIONS: readonly { value: FoundIn; label: string; title: string }[] = [
  { value: "topLevel", label: "Top level", title: "Loose in the dataset, not inside another file" },
  { value: "emailAttachment", label: "Email attachment", title: "Attached to an email" },
  { value: "emailInline", label: "Inline in an email", title: "Shown in an email's body, not attached" },
  { value: "archiveMember", label: "Archive member", title: "Unpacked from a zip, tar, 7z, ..." },
  {
    value: "inDocument",
    label: "In a document",
    title: "An image saved from inside a PDF, Word, PowerPoint or Excel file",
  },
];

export type ChunkSortField = "dateCreated" | "score";

export type SortOrder = "asc" | "desc";

// ─── Filters / Requests ─────────────────────────────────────────────────────

export interface SearchFilters {
  datasetIds?: string[];
  fileId?: string;
  tags?: string[];
  /** What the data itself says (not a user or model tag): any-of include, any-of exclude. */
  sourceTags?: string[];
  excludeSourceTags?: string[];
  messageStates?: string[];
  excludeMessageStates?: string[];
  /** Files of any of these filetype groups, or of any of `filetypes` (a Type tree: whole groups + single types). */
  filetypeGroups?: string[];
  filetypes?: string[];
  /** Emails with (true) or files without (false) true attachments -- images the body shows don't count. */
  hasAttachments?: boolean;
  /** With `hasAttachments`: an attachment of any of these filetype groups or filetypes. */
  attachmentFiletypeGroups?: string[];
  attachmentFiletypes?: string[];
  /** Files found any of these ways. */
  foundIn?: FoundIn[];
  /** Only passages detected as any of these ISO 639-1 languages (`cipher detect-language`). */
  languages?: string[];
  /** Only texts an analyst marked mentions checked (true) or texts not yet checked (false). */
  isMentionsChecked?: boolean;
  /** Passages that mention every one of these entities -- composes with any search mode. */
  entityIds?: string[];
  /** Each group is one person/thing picked as several entities; a passage must mention any of every group. */
  entityGroups?: string[][];
  /** Files with a mention of every one of these values (`normalizedValue`, resolved or not) -- an IP, a name group. */
  mentionValues?: string[];
  /** Where a `mentionValues` hit must be found -- body text vs email headers vs other metadata fields; omit for anywhere. */
  mentionProvenance?: MentionProvenance[];
  /** `all`: every one of `entityIds` / `mentionValues` (entities in one passage); `any`: a file with any of them. */
  mentionMatch?: MentionMatch;
  /** Drop files mentioning any of these entities / values. */
  excludeEntityIds?: string[];
  excludeMentionValues?: string[];
  /** Email header filters (entity ids -- a person/org or an address selector); any-of. */
  sentFrom?: string[];
  sentTo?: string[];
  /** Not sent by / to any of these (the copy shown). */
  excludeSentFrom?: string[];
  excludeSentTo?: string[];
  /** Emails each of these is on, as sender or recipient ("involving A and B"). */
  participants?: string[];
  /** Picker ISO timestamps; sent as `yyyy-MM-dd` days (inclusive). */
  dateFrom?: string;
  dateTo?: string;
  entityTypes?: string[];
  selectorTypes?: string[];
  selectorSubtypes?: string[];
}

export interface BaseChunkSearchParameters {
  filters?: SearchFilters;
  limit?: number;
  page?: number;
  sortBy?: ChunkSortField;
  sortOrder?: SortOrder;
}

/** A person / thing plus what it links to (their addresses, phones) -- the chat assistant's person filter. */
export interface GraphExpand {
  seedEntityIds: string[];
  seedNames: string[];
  maxDepth: number;
  minWeight?: number;
  relationshipTypes?: string[] | null;
}

export interface ChunkTextSearchRequest extends BaseChunkSearchParameters {
  query: string;
  /** Also restrict to `graphExpand`'s seeds and what they link to. */
  graphExpand?: GraphExpand;
  /** Only chunks containing `query` as an exact phrase; always keyword-ranked. */
  exactMatch?: boolean;
  /** Only applied by the semantic/hybrid endpoints -- ignored for BM25 text search, which has no equivalent bounded score to threshold on. */
  minSimilarity?: number;
}

/** Where a filtered entity or mention value occurs, in extracted-text offsets. */
export interface MentionSpan {
  entityId?: string | null;
  normalizedValue?: string | null;
  startOffset: number;
  endOffset: number;
}

// ─── Raw backend shapes (unified /search/{text,semantic,hybrid} router) ───────

interface TextChunkRawBase {
  id: string;
  /** The shared extracted text this slice comes from (every copy of the text shares its chunks); null for a
   * summary of a file without text, which hangs on the file's bytes (`sha256`). */
  textId: string | null;
  sha256?: string | null;
  /** The copy shown: the earliest file holding the text that you can see. */
  fileId: string;
  /** Files / datasets holding the text that you can see. */
  copyCount?: number;
  datasetCount?: number;
  /** A generated description of the whole file (AI summary; offsets 0), not a slice of its text. */
  isSummary?: boolean;
  language?: string | null;
  generatedBy?: string | null;
  chunkIndex: number;
  startOffset: number;
  endOffset: number;
  text: string;
  tags: string[];
  dateCreated: string;
  title?: string;
  score: number;
  /** Matched words/phrases from Elasticsearch highlighting; empty for pure kNN (semantic) results. */
  highlights?: string[];
  mentionSpans?: MentionSpan[];
}

/** A document's text, or an image's (OCR) -- same shape. */
export interface DocumentTextChunkRaw extends TextChunkRawBase {
  filetypeGroup: "document" | "image";
  filename: string;
  /** When the document itself says it was written. */
  dateContentCreated?: string | null;
  pageNumber?: number;
  headingPath?: string[];
}

export interface EmailTextChunkRaw extends TextChunkRawBase {
  filetypeGroup: "email";
  from?: { name?: string | null; value: string } | null;
  dateSent?: string | null;
}

export type SearchChunkRaw = DocumentTextChunkRaw | EmailTextChunkRaw;

/** One file's search hit, as the `/search/*` endpoints actually return it --
 * grouped by file via an Elasticsearch `collapse` in the query itself, not
 * reassembled client-side from a flat chunk list. */
export interface FileSearchResultRaw {
  fileId: string;
  topScore: number;
  topChunkId: string;
  /** Total matching chunks in this file; may exceed `chunks.length` if capped server-side. */
  matchCount: number;
  /** Matching chunks, in reading order. */
  chunks: SearchChunkRaw[];
  /** The file content's current tags (read live -- a chunk's own `tags` is an indexing-time copy). */
  tags: string[];
  /** Tags that came with the data (e.g. Gmail's inbox categories). */
  sourceTags: string[];
  /** A message's states as its source recorded them (spam, sent, ...). */
  messageStates: string[];
}

export type PaginatedFileSearchResponse = PaginatedResponse<FileSearchResultRaw> & {
  /** False for semantic / hybrid: `total` only counts the ranked candidate pool's files, not every match. */
  totalIsExact: boolean;
};

// ─── Normalized UI shapes ───────────────────────────────────────────────────

/** Common row shape the search UI works with, merging document + email chunks. */
export interface SearchChunk {
  id: string;
  textId: string | null;
  fileId: string;
  filetypeGroup: SearchFiletypeGroup;
  /** Filename for documents; subject line for emails -- the real filename is
   * resolved separately via `useFile` once a file is actually opened, since
   * `EmailTextChunk` carries no filename field of its own. */
  displayName: string;
  /** AI-written whole-file description, shown with the annotation marker rather than as the file's own text. */
  isSummary: boolean;
  chunkIndex: number;
  startOffset: number;
  endOffset: number;
  text: string;
  score: number;
  tags: string[];
  /** When it was sent or written, not when it was loaded; null when the file doesn't say. */
  dateContent: string | null;
  /** Email-only: the sender's name, else their address. */
  sender?: string;
  /** Matched words/phrases from Elasticsearch highlighting; empty for pure kNN (semantic) results. */
  highlights: string[];
  /** Mentions of the filtered entities inside this chunk (file-level offsets). */
  mentionSpans: MentionSpan[];
  /** ISO 639-1 language detected for this passage (`cipher detect-language`); null when unknown or not run. */
  language?: string | null;
  /** Document-only: page this chunk's text came from, if known. */
  pageNumber?: number;
  /** Document-only: section heading hierarchy this chunk falls under. */
  headingPath?: string[];
}

export interface GroupedFileResult {
  fileId: string;
  displayName: string;
  filetypeGroup: SearchFiletypeGroup;
  /** Matching chunks for this file, in document reading order (server-capped, see `matchCount`). */
  chunks: SearchChunk[];
  topScore: number;
  /** id of the chunk that scored `topScore` -- the snippet shown for this group and the default selection on click. */
  topChunkId: string;
  /** Total matching chunks in this file; may exceed `chunks.length` if capped server-side. */
  matchCount: number;
  /** Files / datasets you can see holding the same text (one hit per text). */
  copyCount: number;
  datasetCount: number;
  /** The file content's current tags. */
  tags: string[];
  sourceTags: string[];
  messageStates: string[];
}

/** One filetype within its group and how many files of it there are (`GET /search/filetype-facets`). */
export type MentionMatch = "all" | "any";

/** An entity type (a selector type within `selector`) written in the text, and how many texts mention one. */
export interface MentionTypeFacet {
  entityType: string;
  selectorType?: string | null;
  textCount: number;
}

export interface FiletypeFacet {
  filetypeGroup: string;
  filetype: string;
  fileCount: number;
}

/** One value the data itself carries and how many searchable files carry it. */
export interface SourceValueCount {
  value: string;
  fileCount: number;
}

export interface SourceFacets {
  sourceTags: SourceValueCount[];
  messageStates: SourceValueCount[];
}

/** Selecting a search result always includes its matched `chunkId`; `chunkId` stays optional for a plain file-browser-style selection with no match to highlight. */
export interface SearchSelection {
  fileId: string;
  chunkId?: string;
}
