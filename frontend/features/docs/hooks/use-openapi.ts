import { useQuery, useQueryClient } from "@tanstack/react-query";
import { docsService } from "../api";

const openApiQuery = { queryKey: ["docs", "openapi"], queryFn: docsService.getOpenApi, staleTime: Infinity } as const;

export function useOpenApi() {
  return useQuery(openApiQuery);
}

/** Start loading the OpenAPI document ahead of need (e.g. on hover), so a schema opens at once. */
export function usePrefetchOpenApi() {
  const queryClient = useQueryClient();
  return () => queryClient.prefetchQuery(openApiQuery);
}
