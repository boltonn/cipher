import { apiClient } from "@/lib/api-client";
import type {
  NameSuggestion,
  NameSuggestionChoice,
  OrganizationPeopleParameters,
  OrganizationSuggestion,
  OrganizationTree,
  PaginatedOrganizationPeople,
  RelationshipEvidence,
  MovePeopleResult,
  SubUnitsResult,
} from "@/features/organizations/types";

const baseURL = "/entities";
const organizationsURL = "/organizations";

export const organizationsService = {
  getTree: (id: string, datasetIds: string[]) =>
    apiClient
      .get<OrganizationTree>(`${organizationsURL}/${id}/tree`, { params: { datasetIds } })
      .then((res) => res.data),

  listPeople: (id: string, params: OrganizationPeopleParameters) =>
    apiClient
      .get<PaginatedOrganizationPeople>(`${organizationsURL}/${id}/people`, {
        params,
      })
      .then((res) => res.data),

  /** Put organizations under `parentId` (each keeps one parent; an earlier one is replaced). */
  addSubUnits: (parentId: string, unitIds: string[]) =>
    apiClient.post<SubUnitsResult>(`${organizationsURL}/${parentId}/sub-units`, { unitIds }).then((res) => res.data),

  /** Point people's employment / membership links at `organizationId` (another organization in the same chart). */
  movePeople: (organizationId: string, relationshipIds: string[]) =>
    apiClient
      .post<MovePeopleResult>(`${organizationsURL}/${organizationId}/people/move`, { relationshipIds })
      .then((res) => res.data),

  /** Make an organization top level again. */
  removeParent: (id: string) => apiClient.delete(`${organizationsURL}/${id}/parent`).then((res) => res.data),

  getSuggestions: (id: string, datasetIds: string[]) =>
    apiClient
      .get<OrganizationSuggestion[]>(`${organizationsURL}/${id}/suggestions`, { params: { datasetIds } })
      .then((res) => res.data),

  getEvidence: (candidateId: string) =>
    apiClient
      .get<RelationshipEvidence[]>(`${baseURL}/relationship-candidates/${candidateId}/evidence`)
      .then((res) => res.data),

  getNameSuggestions: (id: string, datasetIds: string[]) =>
    apiClient
      .get<NameSuggestion[]>(`${organizationsURL}/${id}/name-suggestions`, { params: { datasetIds } })
      .then((res) => res.data),

  getNameSuggestionEvidence: (ids: string[]) =>
    apiClient
      .get<RelationshipEvidence[]>(`${baseURL}/name-suggestions/evidence`, { params: { ids } })
      .then((res) => res.data),

  /** Settle both names (attach / create + confirm) and add the edge; the reviewer comes from the session. */
  acceptNameSuggestion: (suggestion: NameSuggestion, source: NameSuggestionChoice, target: NameSuggestionChoice) =>
    apiClient
      .post(`${baseURL}/name-suggestions/accept`, {
        datasetId: suggestion.datasetId,
        relationshipType: suggestion.relationshipType,
        role: suggestion.role,
        mentionRelationshipIds: suggestion.mentionRelationshipIds,
        source,
        target,
      })
      .then((res) => res.data),

  dismissNameSuggestion: (mentionRelationshipIds: string[]) =>
    apiClient.post(`${baseURL}/name-suggestions/dismiss`, { mentionRelationshipIds }).then((res) => res.data),

  /** Accept (promote to a real edge) or reject a suggestion; the reviewer comes from the session. */
  resolveSuggestion: (candidateId: string, status: "confirmed" | "rejected") =>
    apiClient
      .post(`${baseURL}/relationship-candidates/${candidateId}/resolve`, {
        status,
      })
      .then((res) => res.data),
};
