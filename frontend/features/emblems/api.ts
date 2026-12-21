import type {
  Emblem,
  EmblemAvatars,
  EmblemClusterParameters,
  EmblemClustersResponse,
  EmblemSearchParameters,
  EmblemSuggestionParameters,
  PaginatedEmblems,
  PaginatedEmblemSuggestions,
} from "@/features/emblems/types";
import { apiClient, baseURL } from "@/lib/api-client";

const emblemsBaseURL = "/emblems";

/** Longer side of an emblem thumbnail: small marks, so a grid never needs more. */
export const EMBLEM_THUMBNAIL_SIZE = 240;

export const emblemsService = {
  /** Just the emblem (its crop of a page or photo, or the whole logo file), resized. */
  getThumbnailUrl: (emblemId: string, size: number = EMBLEM_THUMBNAIL_SIZE) =>
    `${baseURL}${emblemsBaseURL}/${emblemId}/thumbnail?size=${size}`,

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

  unreject: (emblemIds: string[]) =>
    apiClient.post<{ restored: number }>(`${emblemsBaseURL}/unreject`, { emblemIds }).then((res) => res.data),

  // POST /emblems/{id}/primary - the owner's avatar
  setPrimary: (id: string) => apiClient.post<Emblem>(`${emblemsBaseURL}/${id}/primary`).then((res) => res.data),

  // GET /emblems/avatars
  getAvatars: (entityIds: string[]) =>
    apiClient.get<EmblemAvatars>(`${emblemsBaseURL}/avatars`, { params: { entityIds } }).then((res) => res.data),
};
