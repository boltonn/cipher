import type { DiscoverableMatches } from "@/features/datasets/types";
import type { FileRecord } from "@/features/files/types";
import {
  BaseImageSearchParameters,
  ImageAnnotateRequest,
  ImagePublic,
  ImageSimilaritySearchParameters,
  ImageTagRequest,
  ImageTagResult,
  PaginatedImagesResponse,
  PaginatedImageSimilarityResponse,
  TextImageKnnSearchRequest,
} from "@/features/images/types";
import { apiClient, baseURL, humanErrorMessage } from "@/lib/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { isAxiosError } from "axios";

const imagesBaseURL = "/images";

/** Longer-side sizes the image views ask for; the original is only fetched for "Full resolution" / download. */
export const IMAGE_SIZE = { thumbnail: 480, viewer: 2048 } as const;

export const imagesService = {
  /** An image by id: a resized JPEG whose longer side fits `maxSide` (fast), or the original when omitted. */
  getImageUrl: (id: string, maxSide?: number) =>
    `${baseURL}${imagesBaseURL}/${id}/view${maxSide ? `?maxSide=${maxSide}` : ""}`,

  // GET /images/filetypes - distinct file types actually present among images
  getFiletypes: () => apiClient.get<string[]>(`${imagesBaseURL}/filetypes`).then((res) => res.data),
  // GET /images/tags - classification tags images carry (labelled or scored)
  getTags: () => apiClient.get<string[]>(`${imagesBaseURL}/tags`).then((res) => res.data),

  // POST /images - Non KNN search with JSON body
  searchGeneral: (params: BaseImageSearchParameters) =>
    apiClient.post<PaginatedImagesResponse>(`${imagesBaseURL}`, params).then((res) => res.data),

  // GET /search/{id} - Axios serializes 'params' into ?sortBy=...&datasets=...
  searchById: (id: string, params: ImageSimilaritySearchParameters) =>
    apiClient
      .get<PaginatedImageSimilarityResponse>(`${imagesBaseURL}/search/${id}`, { params })
      .then((res) => res.data),

  // POST /search/text - Automatic JSON stringify
  searchByText: (payload: TextImageKnnSearchRequest) =>
    apiClient.post<PaginatedImageSimilarityResponse>(`${imagesBaseURL}/search/text`, payload).then((res) => res.data),

  // POST /search/image - Multipart for file, Query Params for the rest
  searchByUpload: (file: File, params: ImageSimilaritySearchParameters) => {
    const formData = new FormData();
    formData.append("file", file);

    Object.entries(params).forEach(([key, value]) => {
      if (value === undefined || value === null) return;
      if (Array.isArray(value)) {
        value.forEach((item) => formData.append(key, item.toString()));
      } else {
        formData.append(key, value.toString());
      }
    });

    return apiClient
      .post<PaginatedImageSimilarityResponse>(`${imagesBaseURL}/search/image`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
      })
      .then((res) => res.data);
  },

  // POST /search/discoverable - discoverable datasets you can't open holding this photo or a near-identical one
  searchDiscoverable: (imageId: string, params: ImageSimilaritySearchParameters) =>
    apiClient
      .post<DiscoverableMatches>(`${imagesBaseURL}/search/discoverable`, { ...params, imageId })
      .then((res) => res.data),

  // POST /search/image/discoverable - the same for an uploaded photo
  searchDiscoverableByUpload: (file: File, params: ImageSimilaritySearchParameters) => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("page", "1");
    formData.append("limit", "1");
    if (params.minSimilarity != null) formData.append("minSimilarity", params.minSimilarity.toString());
    return apiClient
      .post<DiscoverableMatches>(`${imagesBaseURL}/search/image/discoverable`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
      })
      .then((res) => res.data);
  },

  // GET /images/{id} - single image record by its content id (sha256)
  getById: (id: string): Promise<ImagePublic> =>
    apiClient.get<ImagePublic>(`${imagesBaseURL}/${id}`).then((res) => res.data),

  // PATCH /images/{id} - update tags
  updateTags: (id: string, tags: string[]) =>
    apiClient.patch<ImagePublic>(`${imagesBaseURL}/${id}`, { tags }).then((res) => res.data),

  // POST /images/tag - bulk label: positive, negative, or (no type) clear
  tag: (payload: ImageTagRequest) =>
    apiClient.post<ImageTagResult>(`${imagesBaseURL}/tag`, payload).then((res) => res.data),

  // POST /images/annotate - one tag's positive / negative / cleared labels in one transaction
  annotate: (payload: ImageAnnotateRequest) =>
    apiClient.post<ImageTagResult>(`${imagesBaseURL}/annotate`, payload).then((res) => res.data),

  // GET /files/{id}/image -- a 404 just means this file has no Image record yet
  getByFileId: (fileId: string): Promise<ImagePublic> =>
    apiClient.get<ImagePublic>(`/files/${fileId}/image`, { suppressErrorToast: true }).then((res) => res.data),

  // GET /images/{id}/files -- every file whose content is this image (matched on sha256)
  getFiles: (id: string): Promise<FileRecord[]> =>
    apiClient.get<FileRecord[]>(`${imagesBaseURL}/${id}/files`).then((res) => res.data),
};

export function useImageFiletypes() {
  return useQuery({
    queryKey: ["images", "filetypes"],
    queryFn: imagesService.getFiletypes,
    staleTime: 5 * 60_000,
  });
}

/** The classification tags images carry (labelled or scored), by name -- not the text tags files carry. */
export function useImageTags() {
  return useQuery({
    queryKey: ["images", "tags"],
    queryFn: imagesService.getTags,
    staleTime: 5 * 60_000,
  });
}

/** A 404 (file has no associated Image record) resolves as `isError`, not a thrown/toasted error. */
export function useFileImage(fileId: string | undefined) {
  return useQuery({
    queryKey: ["files", fileId, "image"],
    queryFn: () => imagesService.getByFileId(fileId as string),
    enabled: !!fileId,
    staleTime: 60_000,
    retry: false,
  });
}

/** Every file the image's content was found in; shown on the image detail view. */
export function useImageFiles(imageId: string | undefined) {
  return useQuery({
    queryKey: ["images", imageId, "files"],
    queryFn: () => imagesService.getFiles(imageId as string),
    enabled: !!imageId,
    staleTime: 60_000,
  });
}

export function useUpdateImageTags() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, tags }: { id: string; tags: string[] }) => imagesService.updateTags(id, tags),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["images"] });
    },
    onError: (error) => toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't save the tags"),
  });
}

/** Label a set of images with one tag; accepting or rejecting a predicted tag is the same call. */
export function useTagImages(onSuccess?: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ImageTagRequest) => imagesService.tag(payload),
    onSuccess: ({ updated }, { tag, type }) => {
      queryClient.invalidateQueries({ queryKey: ["images"] });
      const images = `${updated.toLocaleString()} image${updated === 1 ? "" : "s"}`;
      toast.success(
        type === "positive"
          ? `Tagged ${images} “${tag}”`
          : type === "negative"
            ? `Marked ${images} not “${tag}”`
            : `Removed “${tag}” from ${images}`
      );
      onSuccess?.();
    },
    onError: () => toast.error("Couldn't update tags"),
  });
}

/** One image's label for one tag: confirm a prediction (`positive`), reject it (`negative`), or clear it (`null`). */
export function useLabelImageTag() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, tag, label }: { id: string; tag: string; label: "positive" | "negative" | null }) =>
      imagesService.annotate({
        tag,
        positive: label === "positive" ? [id] : [],
        negative: label === "negative" ? [id] : [],
        cleared: label === null ? [id] : [],
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["images"] });
      void queryClient.invalidateQueries({ queryKey: ["files"] });
    },
    onError: () => toast.error("Couldn't save the tag"),
  });
}

/** Save a bulk annotation pass (see `useImageAnnotation`). */
export function useAnnotateImages(onSuccess?: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ImageAnnotateRequest) => imagesService.annotate(payload),
    onSuccess: ({ updated }, { tag }) => {
      queryClient.invalidateQueries({ queryKey: ["images"] });
      toast.success(`Saved “${tag}” on ${updated.toLocaleString()} image${updated === 1 ? "" : "s"}`);
      onSuccess?.();
    },
    onError: () => toast.error("Couldn't save labels"),
  });
}
