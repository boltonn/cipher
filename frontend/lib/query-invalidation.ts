import type { QueryClient } from "@tanstack/react-query";

/**
 * Everything drawn from entities, mentions and their edges. A merge, resolution, new
 * relationship or group changes all of these at once (the graph, counts, review queues,
 * dossiers), so a mutation tagged `meta: KNOWLEDGE_MUTATION` refreshes every one -- never
 * pick a subset by hand.
 */
export const KNOWLEDGE_QUERY_ROOTS = [
  "entities",
  "mentions",
  "persons",
  "entity-matches",
  "entity-merges",
  "relationship-candidates",
  "name-suggestions",
  "email-signatures",
  "events",
  "faces",
  "face-matches",
  "locations",
  "graph",
  "graph-explore",
  "search",
] as const;

export const KNOWLEDGE_MUTATION = { invalidates: "knowledge" } as const;

declare module "@tanstack/react-query" {
  interface Register {
    mutationMeta: { invalidates?: "knowledge" };
  }
}

export function invalidateKnowledge(queryClient: QueryClient) {
  for (const root of KNOWLEDGE_QUERY_ROOTS) {
    queryClient.invalidateQueries({ queryKey: [root] });
  }
}
