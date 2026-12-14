import { apiClient } from "@/lib/api-client";
import type { EntityRelationship, PhoneKind, RelationshipType } from "@/features/entities/types";
import type {
  GraphOverview,
  GraphOverviewParameters,
  RelationshipEvidencePage,
  RelationshipEvidenceParameters,
  RelationshipRowsPage,
  RelationshipTableSearch,
} from "@/features/graph/types";

export const graphService = {
  overview: async (params: GraphOverviewParameters): Promise<GraphOverview> =>
    (await apiClient.get<GraphOverview>("/graph/overview", { params })).data,

  searchRelationships: async (search: RelationshipTableSearch): Promise<RelationshipRowsPage> =>
    (await apiClient.post<RelationshipRowsPage>("/graph/relationships/search", search)).data,

  relationshipEvidence: async (params: RelationshipEvidenceParameters): Promise<RelationshipEvidencePage> =>
    (await apiClient.get<RelationshipEvidencePage>("/graph/relationships/evidence", { params })).data,

  updateRelationship: async (
    id: string,
    update: {
      relationshipType?: RelationshipType;
      weight?: number;
      dateObservedStart?: string | null;
      dateObservedEnd?: string | null;
      phoneKind?: PhoneKind | null;
    }
  ): Promise<EntityRelationship> =>
    (await apiClient.patch<EntityRelationship>(`/graph/relationships/${id}`, update)).data,

  deleteRelationship: async (id: string): Promise<void> => {
    await apiClient.delete(`/graph/relationships/${id}`);
  },
};
