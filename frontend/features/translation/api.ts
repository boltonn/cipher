import { apiClient, baseURL } from "@/lib/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  ChunkTranslation,
  FileTranslation,
  QueryTranslation,
  TranslatedEmailBody,
  Translation,
  TranslationReviewPage,
} from "./types";

export const translationService = {
  translateChunks: async (chunkIds: string[]): Promise<ChunkTranslation[]> =>
    (await apiClient.post<ChunkTranslation[]>("/chunks/translate", { chunkIds })).data,
  /** Translates whatever isn't translated yet, then returns the whole file (cached passages cost nothing). */
  translateFile: async (fileId: string): Promise<FileTranslation> =>
    (await apiClient.post<FileTranslation>(`/files/${fileId}/translation`)).data,
  /** The file itself translated in its own layout (Word rewritten, PDF with an English layer). */
  downloadUrl: (fileId: string) => `${baseURL}/files/${fileId}/translation/download`,
  translateEmail: async (fileId: string): Promise<TranslatedEmailBody> =>
    (await apiClient.post<TranslatedEmailBody>(`/files/${fileId}/translation/email`)).data,
  translateQuery: async (query: string, datasetIds: string[]): Promise<QueryTranslation[]> =>
    (await apiClient.post<QueryTranslation[]>("/search/query-translations", { query, datasetIds })).data,
  review: async (datasetId: string, page: number, limit: number): Promise<TranslationReviewPage> =>
    (
      await apiClient.get<TranslationReviewPage>(`/datasets/${datasetId}/translations/review`, {
        params: { page, limit },
      })
    ).data,
  correct: async (id: string, textTranslated: string): Promise<Translation> =>
    (await apiClient.put<Translation>(`/translations/${id}`, { textTranslated })).data,
};

/** English for these search hits, in one request; off until `enabled`. */
export function useChunkTranslations(chunkIds: string[], enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "chunks", chunkIds],
    queryFn: () => translationService.translateChunks(chunkIds),
    enabled: enabled && chunkIds.length > 0,
    staleTime: Infinity,
    select: (rows) => new Map(rows.map((row) => [row.chunkId, row])),
  });
}

/** A file's text in English (translated on first open, read from the cache after). */
export function useFileTranslation(fileId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "file", fileId],
    queryFn: () => translationService.translateFile(fileId!),
    enabled: enabled && !!fileId,
    staleTime: Infinity,
  });
}

/** An email's HTML body in English, block by block (links, images and styles kept). */
export function useTranslatedEmail(fileId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "email", fileId],
    queryFn: () => translationService.translateEmail(fileId),
    enabled,
    staleTime: Infinity,
  });
}

/** The search query in the searched datasets' most common other languages, for keyword search across them. */
export function useQueryTranslations(query: string, datasetIds: string[], enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "query", query, datasetIds],
    queryFn: () => translationService.translateQuery(query, datasetIds),
    enabled: enabled && !!query.trim(),
    staleTime: Infinity,
    retry: false,
  });
}

/** A dataset's translations that failed a check and nobody has corrected or accepted yet. */
export function useTranslationReview(datasetId: string, page: number, limit: number, enabled = true) {
  return useQuery({
    queryKey: ["translations", "review", datasetId, page, limit],
    queryFn: () => translationService.review(datasetId, page, limit),
    enabled,
    placeholderData: (previous) => previous,
  });
}

/** Save an analyst's fix; it applies to every file containing the same passage. */
export function useCorrectTranslation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, textTranslated }: { id: string; textTranslated: string }) =>
      translationService.correct(id, textTranslated),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["translations"] }),
  });
}
