import { entitiesService } from "@/features/entities/api";
import { useQuery } from "@tanstack/react-query";

export const entityAttributesKey = (entityId: string) => ["entities", "attributes", entityId];

/** Every value the data gives an entity's attributes (date of birth, sex, ...), with conflicts. */
export function useEntityAttributes(entityId: string) {
  return useQuery({
    queryKey: entityAttributesKey(entityId),
    queryFn: () => entitiesService.getEntityAttributes(entityId),
  });
}
