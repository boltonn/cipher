// @/features/search/api.ts
import type { DiscoverableMatches } from "@/features/datasets/types";
import { apiClient } from "@/lib/api-client";
import type {
  ChunkTextSearchRequest,
  FileSearchResultRaw,
  FiletypeFacet,
  MentionTypeFacet,
  GroupedFileResult,
  PaginatedFileSearchResponse,
  SearchChunk,
  SearchChunkRaw,
  SourceFacets,
  SourceValueCount,
} from "./types";

export function toSearchChunk(raw: SearchChunkRaw): SearchChunk {
  return {
    id: raw.id,
    textId: raw.textId,
    fileId: raw.fileId,
    filetypeGroup: raw.filetypeGroup,
    displayName: raw.filetypeGroup === "email" ? (raw.title ?? "(no subject)") : raw.filename,
    isSummary: raw.isSummary ?? false,
    language: raw.language ?? null,
    chunkIndex: raw.chunkIndex,
    startOffset: raw.startOffset,
    endOffset: raw.endOffset,
    text: raw.text,
    score: raw.score,
    tags: raw.tags,
    dateContent: (raw.filetypeGroup === "email" ? raw.dateSent : raw.dateContentCreated) ?? null,
    sender: raw.filetypeGroup === "email" ? raw.from?.name || raw.from?.value : undefined,
    highlights: raw.highlights ?? [],
    mentionSpans: raw.mentionSpans ?? [],
    pageNumber: raw.filetypeGroup === "email" ? undefined : raw.pageNumber,
    headingPath: raw.filetypeGroup === "email" ? undefined : raw.headingPath,
  };
}

export function toGroupedFileResult(raw: FileSearchResultRaw): GroupedFileResult {
  const chunks = raw.chunks.map(toSearchChunk);
  const topChunk = chunks.find((c) => c.id === raw.topChunkId) ?? chunks[0];
  const topRaw = raw.chunks.find((c) => c.id === raw.topChunkId) ?? raw.chunks[0];
  return {
    fileId: raw.fileId,
    displayName: topChunk.displayName,
    filetypeGroup: topChunk.filetypeGroup,
    chunks,
    topScore: raw.topScore,
    topChunkId: raw.topChunkId,
    matchCount: raw.matchCount,
    copyCount: topRaw?.copyCount ?? 1,
    datasetCount: topRaw?.datasetCount ?? 1,
    tags: raw.tags ?? [],
    sourceTags: raw.sourceTags ?? [],
    messageStates: raw.messageStates ?? [],
  };
}

const searchBaseURL = "/search";

export const searchService = {
  // POST /search/text -- BM25 across documents and emails together, grouped by file server-side
  searchText: (payload: ChunkTextSearchRequest): Promise<PaginatedFileSearchResponse> =>
    apiClient.post<PaginatedFileSearchResponse>(`${searchBaseURL}/text`, payload).then((res) => res.data),

  // POST /search/text/discoverable -- discoverable datasets you can't open that also match (names only)
  searchTextDiscoverable: (payload: ChunkTextSearchRequest): Promise<DiscoverableMatches> =>
    apiClient.post<DiscoverableMatches>(`${searchBaseURL}/text/discoverable`, payload).then((res) => res.data),

  // POST /search/semantic
  searchSemantic: (payload: ChunkTextSearchRequest): Promise<PaginatedFileSearchResponse> =>
    apiClient.post<PaginatedFileSearchResponse>(`${searchBaseURL}/semantic`, payload).then((res) => res.data),

  // GET /search/source-facets -- tags and message states that came with the data, with file counts
  sourceFacets: (datasetIds?: string[]): Promise<SourceFacets> =>
    apiClient.get<SourceFacets>(`${searchBaseURL}/source-facets`, { params: { datasetIds } }).then((res) => res.data),

  filetypeFacets: (datasetIds?: string[], attachments = false): Promise<FiletypeFacet[]> =>
    apiClient
      .get<FiletypeFacet[]>(`${searchBaseURL}/filetype-facets`, { params: { datasetIds, attachments } })
      .then((res) => res.data),

  mentionTypeFacets: (datasetIds?: string[]): Promise<MentionTypeFacet[]> =>
    apiClient
      .get<MentionTypeFacet[]>(`${searchBaseURL}/mention-type-facets`, { params: { datasetIds } })
      .then((res) => res.data),

  languageFacets: (datasetIds?: string[]): Promise<SourceValueCount[]> =>
    apiClient
      .get<SourceValueCount[]>(`${searchBaseURL}/language-facets`, { params: { datasetIds } })
      .then((res) => res.data),

  // POST /search/hybrid
  searchHybrid: (payload: ChunkTextSearchRequest): Promise<PaginatedFileSearchResponse> =>
    apiClient.post<PaginatedFileSearchResponse>(`${searchBaseURL}/hybrid`, payload).then((res) => res.data),
};
