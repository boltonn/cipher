import { useQuery } from "@tanstack/react-query";
import { docsService } from "../api";

export function useOpenApi() {
  return useQuery({ queryKey: ["docs", "openapi"], queryFn: docsService.getOpenApi, staleTime: Infinity });
}
