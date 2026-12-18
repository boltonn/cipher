import type { DiscoverableMatches } from "@/features/datasets/types";
import {
  BaseFaceSearchParameters,
  DetectedFace,
  FaceAssignment,
  FaceMatch,
  FaceMatchSearchParameters,
  FaceMatchStatusType,
  FaceRejection,
  FaceRejectionResult,
  FaceRepresentativeUpdate,
  FaceSimilaritySearchParameters,
  PaginatedFaceMatchesResponse,
  PaginatedFaceSimilarityResponse,
  PaginatedFacesResponse,
  FacePublic,
} from "@/features/faces/types";
import { apiClient, baseURL } from "@/lib/api-client";

const facesBaseURL = "/faces";

export const facesService = {
  // Source image a face was detected in: resized to maxSide for display, the original without it
  getFaceViewUrl: (id: string, maxSide?: number) =>
    `${baseURL}${facesBaseURL}/${id}/view${maxSide ? `?maxSide=${maxSide}` : ""}`,

  // Cached padded crop of just the face (longer side `size`, default 320) -- grids, cards, previews
  getFaceThumbnailUrl: (id: string, size?: number) =>
    `${baseURL}${facesBaseURL}/${id}/thumbnail${size ? `?size=${size}` : ""}`,

  // POST /faces - filter/paginate
  search: (params: BaseFaceSearchParameters) =>
    apiClient.post<PaginatedFacesResponse>(facesBaseURL, params).then((res) => res.data),

  // GET /faces/search/{id} - find faces similar to an existing face
  searchById: (id: string, params: FaceSimilaritySearchParameters) =>
    apiClient
      .get<PaginatedFaceSimilarityResponse>(`${facesBaseURL}/search/${id}`, {
        params,
      })
      .then((res) => res.data),

  // POST /faces/search/image - find faces similar to an uploaded photo
  //
  searchByUpload: (file: File, params: FaceSimilaritySearchParameters) => {
    const formData = new FormData();
    formData.append("file", file);
    if (params.page != null) formData.append("page", params.page.toString());
    if (params.limit != null) formData.append("limit", params.limit.toString());
    if (params.sortBy != null) formData.append("sortBy", params.sortBy);
    if (params.sortOrder != null) formData.append("sortOrder", params.sortOrder);
    if (params.minSimilarity != null) formData.append("minSimilarity", params.minSimilarity.toString());
    return apiClient
      .post<PaginatedFaceSimilarityResponse>(`${facesBaseURL}/search/image`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
      })
      .then((res) => res.data);
  },

  // POST /faces/detect - detect all faces in an uploaded photo, no persistence
  detect: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient
      .post<DetectedFace[]>(`${facesBaseURL}/detect`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
      })
      .then((res) => res.data);
  },

  // POST /faces/search/embedding - find faces similar to a chosen embedding
  // (e.g. one the caller picked from a multi-face /detect result)
  searchByEmbedding: (embedding: number[], params: FaceSimilaritySearchParameters) =>
    apiClient
      .post<PaginatedFaceSimilarityResponse>(`${facesBaseURL}/search/embedding`, {
        ...params,
        embedding,
      })
      .then((res) => res.data),

  // POST /faces/search/discoverable - discoverable datasets you can't open with a face like this one (names only)
  searchDiscoverable: (query: { faceId: string } | { embedding: number[] }, params: FaceSimilaritySearchParameters) =>
    apiClient
      .post<DiscoverableMatches>(`${facesBaseURL}/search/discoverable`, { ...params, ...query })
      .then((res) => res.data),

  getById: (id: string) => apiClient.get<FacePublic>(`${facesBaseURL}/${id}`).then((res) => res.data),

  assign: (id: string, payload: FaceAssignment) =>
    apiClient.patch<FacePublic>(`${facesBaseURL}/${id}/assign`, payload).then((res) => res.data),

  // POST /faces/assign - assign (or, with personId null, unassign) many faces at once
  assignMany: (faceIds: string[], payload: FaceAssignment) =>
    apiClient.post<number>(`${facesBaseURL}/assign`, { ...payload, faceIds }).then((res) => res.data),

  setRepresentative: (id: string, payload: FaceRepresentativeUpdate) =>
    apiClient.patch<FacePublic>(`${facesBaseURL}/${id}/representative`, payload).then((res) => res.data),

  // POST /faces/reject - mark faces "not a face"; similar unassigned faces are auto-rejected too
  reject: (payload: FaceRejection) =>
    apiClient.post<FaceRejectionResult>(`${facesBaseURL}/reject`, payload).then((res) => res.data),

  // POST /faces/unreject - undo; auto-rejections no longer backed by a manual one are released
  unreject: (faceIds: string[]) =>
    apiClient.post<FaceRejectionResult>(`${facesBaseURL}/unreject`, { faceIds }).then((res) => res.data),

  delete: (id: string) => apiClient.delete<boolean>(`${facesBaseURL}/${id}`).then((res) => res.data),

  // GET /faces/matches - candidate face-to-person matches awaiting (or having received) review
  listMatches: (params: FaceMatchSearchParameters) =>
    apiClient.get<PaginatedFaceMatchesResponse>(`${facesBaseURL}/matches`, { params }).then((res) => res.data),

  // PATCH /faces/matches/{id} - confirm or reject a candidate match
  resolveMatch: (id: string, status: FaceMatchStatusType, reviewNote?: string) =>
    apiClient.patch<FaceMatch>(`${facesBaseURL}/matches/${id}`, { status, reviewNote }).then((res) => res.data),
};
