import { apiClient, baseURL } from "@/lib/api-client";
import type { PaginatedResponse } from "@/types/common";
import type {
  DocumentConflict,
  IdentityDocument,
  IdentityDocumentCorrection,
  IdentityDocumentListParams,
  MrzCheckRequest,
  MrzCheckResult,
} from "@/features/identity-documents/types";

const url = "/identity-documents";

export const identityDocumentsService = {
  list: (params: IdentityDocumentListParams) =>
    apiClient.get<PaginatedResponse<IdentityDocument>>(url, { params }).then((res) => res.data),

  conflicts: (params: { datasetIds?: string[]; personId?: string }) =>
    apiClient.get<DocumentConflict[]>(`${url}/conflicts`, { params }).then((res) => res.data),

  get: (id: string) => apiClient.get<IdentityDocument>(`${url}/${id}`).then((res) => res.data),

  correct: (id: string, correction: IdentityDocumentCorrection) =>
    apiClient.put<IdentityDocument>(`${url}/${id}`, correction).then((res) => res.data),

  checkMrz: (request: MrzCheckRequest) =>
    apiClient.post<MrzCheckResult>(`${url}/check-mrz`, request).then((res) => res.data),

  reject: (id: string) => apiClient.post<IdentityDocument>(`${url}/${id}/reject`).then((res) => res.data),

  restore: (id: string) => apiClient.delete<IdentityDocument>(`${url}/${id}/reject`).then((res) => res.data),

  /** The image, or the PDF page the document is on, as a JPEG. */
  /** The page as a JPEG; `turn` (counter-clockwise degrees) defaults to upright by its portrait. */
  imageUrl: (id: string, maxDim = 1600, turn?: number) =>
    `${baseURL}${url}/${id}/image?max=${maxDim}${turn == null ? "" : `&turn=${turn}`}`,
};
