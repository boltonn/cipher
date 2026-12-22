import { isAxiosError } from "axios";
import type {
  FileBrowserRequest,
  FileBrowserResponse,
  FileRecord,
  FileSummary,
  FileTables,
  FileText,
  PageBlockUpdate,
  PageBlock,
  PageBlockCreate,
  PageBlockRemove,
  TextCopies,
  TextCorrectionRequest,
  TextCorrectionSummary,
} from "@/features/files/types";
import { apiClient, baseURL, humanErrorMessage } from "@/lib/api-client";
import { keepPreviousData, queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

export const filesService = {
  /** Label many files' content with one tag, as the current user. */
  tagMany: async (tag: string, fileIds: string[]): Promise<void> => {
    await apiClient.post("/files/tag", { tag, fileIds });
  },
  /** Files you can see holding a text (a text span's mentions point at the text, not a file). */
  getTextCopies: async (textId: string): Promise<TextCopies> => {
    const { data } = await apiClient.get<TextCopies>(`/files/texts/${textId}/copies`);
    return data;
  },
  getById: async (id: string): Promise<FileRecord> => {
    const { data } = await apiClient.get<FileRecord>(`/files/${id}`);
    return data;
  },
  /** The cached summary, or null when the file hasn't been summarized (404). */
  getSummary: async (id: string): Promise<FileSummary | null> => {
    try {
      const { data } = await apiClient.get<FileSummary>(`/files/${id}/summary`, {
        suppressErrorToast: true,
      });
      return data;
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) return null;
      throw error;
    }
  },
  summarize: async (id: string, force = false): Promise<FileSummary> => {
    const { data } = await apiClient.post<FileSummary>(`/files/${id}/summary`, null, {
      params: { force: force || undefined },
    });
    return data;
  },
  setTags: async (id: string, tags: string[]): Promise<FileRecord> => {
    const { data } = await apiClient.put<FileRecord>(`/files/${id}/tags`, {
      tags,
    });
    return data;
  },
  /** Toggle one label of yours on the file's content: set it, or clear it when it is already set. */
  toggleTag: async (id: string, tag: string, type: "positive" | "negative"): Promise<FileRecord> => {
    const { data } = await apiClient.patch<FileRecord>(`/files/${id}/tag`, { tag, type });
    return data;
  },
  browseDataset: async (datasetId: string, params?: FileBrowserRequest): Promise<FileBrowserResponse> => {
    const { data } = await apiClient.get<FileBrowserResponse>(`/datasets/${datasetId}/browse`, {
      params,
    });
    return data;
  },
  /** Files found inside it: an email's attachments, an archive's members (path order). */
  getChildren: async (id: string, { attachmentsOnly = false } = {}): Promise<FileRecord[]> => {
    const { data } = await apiClient.get<FileRecord[]>(`/files/${id}/children`, {
      params: attachmentsOnly ? { attachmentsOnly } : undefined,
    });
    return data;
  },
  getFileUrl: (id: string) => `${baseURL}/files/${id}/view`,
  /** Browser-displayable JPEG (HEIC transcoded server-side); no Image pipeline row needed. */
  getPreviewUrl: (id: string, maxDim = 2048) => `${baseURL}/files/${id}/preview?max=${maxDim}`,
  // A 404 here just means "not extracted/indexed yet" -- not an error worth toasting.
  getFileText: async (id: string): Promise<FileText> => {
    const { data } = await apiClient.get<FileText>(`/files/${id}/text`, {
      suppressErrorToast: true,
    });
    return data;
  },
  /** Mark (or unmark) every mention in the file's text as right -- every copy shares the text. */
  setMentionsChecked: async (id: string, isChecked: boolean): Promise<void> => {
    await apiClient.put(`/files/${id}/text/mentions-checked`, { isChecked });
  },

  /** Replace an OCR'd text on every copy of the file; `dryRun` only reports what would change. */
  correctText: async (id: string, body: TextCorrectionRequest): Promise<TextCorrectionSummary> => {
    const { data } = await apiClient.put<TextCorrectionSummary>(`/files/${id}/text`, body);
    return data;
  },
  /** Move or resize OCR block `index` of the file's `layout`, on every copy of the file. */
  addTextBlock: async (id: string, body: PageBlockCreate): Promise<TextCorrectionSummary> => {
    const { data } = await apiClient.post<TextCorrectionSummary>(`/files/${id}/text/blocks`, body);
    return data;
  },

  removeTextBlock: async (id: string, index: number, params: PageBlockRemove): Promise<TextCorrectionSummary> => {
    const { data } = await apiClient.delete<TextCorrectionSummary>(`/files/${id}/text/blocks/${index}`, { params });
    return data;
  },

  /** Merge OCR blocks (their places in `layout`) into one box; the file's text is unchanged. */
  mergeBlocks: async (id: string, indexes: number[]): Promise<PageBlock> => {
    const { data } = await apiClient.post<PageBlock>(`/files/${id}/text/blocks/merge`, { indexes });
    return data;
  },

  correctBlock: async (id: string, index: number, update: PageBlockUpdate): Promise<PageBlock> => {
    const { data } = await apiClient.put<PageBlock>(`/files/${id}/text/blocks/${index}`, update);
    return data;
  },
  // A 404 here just means "not extracted yet, or nothing tabular in this file" -- not an error worth toasting.
  getFileTable: async (id: string): Promise<FileTables> => {
    const { data } = await apiClient.get<FileTables>(`/files/${id}/table`, {
      suppressErrorToast: true,
    });
    return data;
  },
};

/** Set a file's tags; the cached file record is replaced with the server's. */
export function useSetFileTags(fileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (tags: string[]) => filesService.setTags(fileId, tags),
    onSuccess: (file) => queryClient.setQueryData(["files", fileId], file),
    onError: (error) => toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't save the tags"),
  });
}

/** Confirm a predicted tag (`positive`), reject it (`negative`), or clear a "not" (`null`). */
export function useLabelFileTag(fileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, label }: { tag: string; label: "positive" | "negative" | null }) =>
      filesService.toggleTag(fileId, tag, label ?? "negative"),
    onSuccess: (file) => {
      queryClient.setQueryData(["files", fileId], file);
      void queryClient.invalidateQueries({ queryKey: ["images"] });
    },
    onError: (error) => toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't save the tag"),
  });
}

export function useFileSummary(fileId: string) {
  return useQuery({
    queryKey: ["files", fileId, "summary"],
    queryFn: () => filesService.getSummary(fileId),
    staleTime: 60_000,
  });
}

/** Summarize a file with the LLM (slow: ~20s); the result is cached server-side as a summary chunk. */
export function useSummarizeFile(fileId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (force: boolean) => filesService.summarize(fileId, force),
    onSuccess: (summary) => queryClient.setQueryData(["files", fileId, "summary"], summary),
  });
}

export const fileQueryOptions = (fileId: string | undefined) =>
  queryOptions({
    queryKey: ["files", fileId],
    queryFn: () => filesService.getById(fileId as string),
    enabled: !!fileId,
    staleTime: 60_000,
  });

export function useFile(fileId: string | undefined) {
  return useQuery(fileQueryOptions(fileId));
}

export function useTextCopies(textId: string | undefined) {
  return useQuery({
    queryKey: ["files", "texts", textId, "copies"],
    queryFn: () => filesService.getTextCopies(textId as string),
    enabled: !!textId,
    staleTime: 60_000,
  });
}

export function useFileChildren(fileId: string | undefined) {
  return useQuery({
    queryKey: ["files", fileId, "children"],
    queryFn: () => filesService.getChildren(fileId as string),
    enabled: !!fileId,
    staleTime: 60_000,
  });
}

/**
 * A file's extracted text; `null` when the file has none (photos, code, archives), without asking for it.
 * A 404 (text gone since the file was loaded) resolves as `isError`, not a thrown/toasted error.
 */
export function useFileText(fileId: string | undefined) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["files", fileId, "text"],
    queryFn: async () => {
      const file = await qc.ensureQueryData(fileQueryOptions(fileId));
      return file.textId ? filesService.getFileText(file.id) : null;
    },
    enabled: !!fileId,
    staleTime: 60_000,
    retry: false,
  });
}

/** Mark a file's text as having checked mentions (gold / retraining data); refreshes the text's state. */
export function useSetMentionsChecked(fileId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (isChecked: boolean) => filesService.setMentionsChecked(fileId, isChecked),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["files"] }),
  });
}

/** Correct a file's OCR text; a saved correction refreshes its text and mentions (every copy shares them). */
export function useCorrectFileText(fileId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TextCorrectionRequest) => filesService.correctText(fileId, body),
    onSuccess: (_, body) => {
      if (body.dryRun) return;
      qc.invalidateQueries({ queryKey: ["files"] });
      qc.invalidateQueries({ queryKey: ["mentions"] });
      qc.invalidateQueries({ queryKey: ["search"] });
    },
  });
}

/** After a saved block change: the file's text and mentions, and its English (drawn from the blocks). */
function useRefreshCorrectedText(fileId: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["files"] });
    qc.invalidateQueries({ queryKey: ["mentions"] });
    qc.invalidateQueries({ queryKey: ["translations", "file-preview", fileId] });
    qc.invalidateQueries({ queryKey: ["search"] });
  };
}

/** Add a block of text OCR missed (a drawn box and its text); a dry run only reports. */
export function useAddTextBlock(fileId: string) {
  const refresh = useRefreshCorrectedText(fileId);
  return useMutation({
    mutationFn: (body: PageBlockCreate) => filesService.addTextBlock(fileId, body),
    onSuccess: (_, body) => !body.dryRun && refresh(),
  });
}

/** Remove an OCR block that isn't text, box and text; a dry run only reports. */
export function useRemoveTextBlock(fileId: string) {
  const refresh = useRefreshCorrectedText(fileId);
  return useMutation({
    mutationFn: ({ index, ...params }: PageBlockRemove & { index: number }) =>
      filesService.removeTextBlock(fileId, index, params),
    onSuccess: (_, body) => !body.dryRun && refresh(),
  });
}

/** Correct where an OCR block sits or its label; refreshes the file's text and its English version. */
export function useMergeBlocks(fileId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (indexes: number[]) => filesService.mergeBlocks(fileId, indexes),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["files", fileId] });
      qc.invalidateQueries({ queryKey: ["translations", "file-preview", fileId] });
    },
  });
}

export function useCorrectBlock(fileId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ index, ...update }: { index: number } & PageBlockUpdate) =>
      filesService.correctBlock(fileId, index, update),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["files", fileId] });
      qc.invalidateQueries({ queryKey: ["translations", "file-preview", fileId] });
    },
  });
}

/** A 404 (not yet extracted, or nothing tabular) resolves as `isError`, not a thrown/toasted error. */
export function useFileTable(fileId: string | undefined) {
  return useQuery({
    queryKey: ["files", fileId, "table"],
    queryFn: () => filesService.getFileTable(fileId as string),
    enabled: !!fileId,
    staleTime: 60_000,
    retry: false,
  });
}

/**
 * Paginated, path-scoped browser for a dataset's files. The backend caps
 * `limit` at 100 per page regardless of what's requested, so this stays safe
 * even for directories with thousands of entries -- `keepPreviousData` just
 * avoids a loading flash between page/folder navigations.
 */
export function useDatasetFileBrowser(datasetId: string | undefined, params: FileBrowserRequest) {
  return useQuery({
    queryKey: ["datasets", datasetId, "browse", params],
    queryFn: () => filesService.browseDataset(datasetId as string, params),
    enabled: !!datasetId,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
}

/** Tag many files at once; cached file records are refetched so their tags show. */
export function useTagFiles() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, fileIds }: { tag: string; fileIds: string[] }) => filesService.tagMany(tag, fileIds),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["files"] }),
  });
}
