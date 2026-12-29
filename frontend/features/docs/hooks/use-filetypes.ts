import { useQuery } from "@tanstack/react-query";
import { docsService } from "../api";

export function useFiletypes() {
  return useQuery({ queryKey: ["docs", "filetypes"], queryFn: docsService.getFiletypes, staleTime: Infinity });
}
