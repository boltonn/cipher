import { entitiesService } from "@/features/entities/api";
import type { RestrictedEvidenceKind } from "@/features/entities/types";
import { useQuery } from "@tanstack/react-query";

export const restrictedEvidenceKey = (entityId: string) => ["entities", "restricted-evidence", entityId];

/** Evidence about an entity the reader can't see, of one kind (none for admins). */
export function useRestrictedEvidence(entityId: string, kind: RestrictedEvidenceKind, enabled = true) {
  return useQuery({
    enabled,
    queryKey: restrictedEvidenceKey(entityId),
    queryFn: () => entitiesService.getRestrictedEvidence(entityId),
    select: (evidence) => evidence.find((item) => item.kind === kind),
  });
}
