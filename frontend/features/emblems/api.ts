import type {
  Emblem,
  EmblemAvatars,
  EmblemBox,
  EmblemClusterParameters,
  EmblemClustersResponse,
  EmblemSearchParameters,
  EmblemSuggestionParameters,
  PaginatedEmblemSuggestions,
  PaginatedEmblems,
} from "@/features/emblems/types";
import { apiClient, baseURL } from "@/lib/api-client";

const emblemsBaseURL = "/emblems";

/** Longer side of an emblem thumbnail: small marks, so a grid never needs more. */
export const EMBLEM_THUMBNAIL_SIZE = 240;

export const emblemsService = {
  /** Just the emblem (its crop of a page or photo, or the whole logo file), resized. */
  /** `version` (the emblem's `dateUpdated`) makes a redrawn box a new URL past the immutable cache. */
  getThumbnailUrl: (emblemId: string, size: number = EMBLEM_THUMBNAIL_SIZE, version?: string | null) =>
    `${baseURL}${emblemsBaseURL}/${emblemId}/thumbnail?size=${size}${version ? `&v=${encodeURIComponent(version)}` : ""}`,

  // GET /emblems/suggestions - owner proposals, one per look-alike group and owner
  listSuggestions: (params: EmblemSuggestionParameters) =>
    apiClient.get<PaginatedEmblemSuggestions>(`${emblemsBaseURL}/suggestions`, { params }).then((res) => res.data),

  // GET /emblems - by status or owner, most-seen first
  list: (params: EmblemSearchParameters) =>
    apiClient.get<PaginatedEmblems>(emblemsBaseURL, { params }).then((res) => res.data),

  // GET /emblems/unidentified - look-alike unassigned emblems, one group per mark
  listUnidentified: (params: EmblemClusterParameters) =>
    apiClient.get<EmblemClustersResponse>(`${emblemsBaseURL}/unidentified`, { params }).then((res) => res.data),

  // POST /emblems/matches/review - accepting assigns the emblem to that owner
  reviewMatches: (matchIds: string[], isAccepted: boolean) =>
    apiClient
      .post<{ reviewed: number }>(`${emblemsBaseURL}/matches/review`, { matchIds, isAccepted })
      .then((res) => res.data),

  // POST /emblems/assign - 422 unless the entity is an organization or a club group
  assign: (emblemIds: string[], entityId: string) =>
    apiClient.post<{ assigned: number }>(`${emblemsBaseURL}/assign`, { emblemIds, entityId }).then((res) => res.data),

  unassign: (emblemIds: string[]) =>
    apiClient.post<{ unassigned: number }>(`${emblemsBaseURL}/unassign`, { emblemIds }).then((res) => res.data),

  // POST /emblems/reject - "Not an emblem"
  reject: (emblemIds: string[]) =>
    apiClient.post<{ rejected: number }>(`${emblemsBaseURL}/reject`, { emblemIds }).then((res) => res.data),

  // POST /emblems/separate - take emblems out of their look-alike group into one of their own
  separate: (emblemIds: string[]) =>
    apiClient.post<{ separated: number }>(`${emblemsBaseURL}/separate`, { emblemIds }).then((res) => res.data),

  // POST /emblems/regroup - undo separate
  regroup: (emblemIds: string[], lookAlikeGroup: string | null) =>
    apiClient
      .post<{ regrouped: number }>(`${emblemsBaseURL}/regroup`, { emblemIds, lookAlikeGroup })
      .then((res) => res.data),

  unreject: (emblemIds: string[]) =>
    apiClient.post<{ restored: number }>(`${emblemsBaseURL}/unreject`, { emblemIds }).then((res) => res.data),

  // POST /emblems - box an emblem the model missed
  draw: (imageId: string, boundingBox: EmblemBox) =>
    apiClient.post<Emblem>(emblemsBaseURL, { imageId, boundingBox }).then((res) => res.data),

  // PUT /emblems/{id}/box - redraw its box
  setBox: (id: string, boundingBox: EmblemBox) =>
    apiClient.put<Emblem>(`${emblemsBaseURL}/${id}/box`, { boundingBox }).then((res) => res.data),

  // POST /emblems/{id}/primary - the owner's avatar
  setPrimary: (id: string) => apiClient.post<Emblem>(`${emblemsBaseURL}/${id}/primary`).then((res) => res.data),

  // GET /emblems/avatars
  getAvatars: (entityIds: string[]) =>
    apiClient.get<EmblemAvatars>(`${emblemsBaseURL}/avatars`, { params: { entityIds } }).then((res) => res.data),
};
