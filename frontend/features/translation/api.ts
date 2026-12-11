import { apiClient, baseURL } from "@/lib/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  ChunkTranslation,
  FilePage,
  FileTranslation,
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
  /** The translated file as a blob, to show in the viewer (built once server-side, then cached); a PDF's `page` alone. */
  translatedFile: async (fileId: string, page?: number): Promise<Blob> =>
    (
      await apiClient.get<Blob>(`/files/${fileId}/translation/download`, {
        params: { inline: true, page },
        responseType: "blob",
      })
    ).data,
  /** The PDF page holding the text at `offset` (a search hit), where the English view opens. */
  filePage: async (fileId: string, offset: number): Promise<FilePage> =>
    (await apiClient.get<FilePage>(`/files/${fileId}/translation/page`, { params: { offset } })).data,
  translateEmail: async (fileId: string): Promise<TranslatedEmailBody> =>
    (await apiClient.post<TranslatedEmailBody>(`/files/${fileId}/translation/email`)).data,
  review: async (datasetId: string, page: number, limit: number): Promise<TranslationReviewPage> =>
    (
      await apiClient.get<TranslationReviewPage>(`/datasets/${datasetId}/translations/review`, {
        params: { page, limit },
      })
    ).data,
  correct: async (id: string, textTranslated: string): Promise<Translation> =>
    (await apiClient.put<Translation>(`/translations/${id}`, { textTranslated })).data,
};

/** English for these search hits, in one request; off until `enabled`. Only hits with a translated
 * paragraph are in the map -- an English hit counts when it holds a paragraph in another language. */
export function useChunkTranslations(chunkIds: string[], enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "chunks", chunkIds],
    queryFn: () => translationService.translateChunks(chunkIds),
    enabled: enabled && chunkIds.length > 0,
    staleTime: Infinity,
    select: (rows) =>
      new Map(
        rows.flatMap((row) =>
          row.segments.some((s) => s.translation)
            ? [[row.chunkId, { ...row, translatedFrom: translatedFrom(row) }] as const]
            : []
        )
      ),
  });
}

/** The language a hit's English was translated from: the chunk's own, or its first translated paragraph's. */
function translatedFrom(row: ChunkTranslation): string | null {
  if (row.language && row.language !== "en") return row.language;
  const segment = row.segments.find((s) => s.translation);
  return segment?.language ?? segment?.translation?.sourceLanguage ?? null;
}

/** The file itself in English, as an object URL for the viewers; off until `enabled`. */
export function useTranslatedFile(fileId: string, enabled: boolean, page?: number) {
  return useQuery({
    queryKey: ["translations", "file-preview", fileId, page ?? "all"],
    queryFn: async () => URL.createObjectURL(await translationService.translatedFile(fileId, page)),
    enabled,
    staleTime: Infinity,
    retry: false,
  });
}

/** Which page of a PDF its English view opens on, for the text at `offset`; an error means "build it whole". */
export function useTranslatedFilePage(fileId: string, offset: number, enabled: boolean) {
  return useQuery({
    queryKey: ["translations", "file-page", fileId, offset],
    queryFn: () => translationService.filePage(fileId, offset),
    enabled,
    staleTime: Infinity,
    retry: false,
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
