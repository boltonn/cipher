"use client";

import {
  MutationCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { isPageInterrupt } from "@/lib/api-errors";
import { invalidateKnowledge } from "@/lib/query-invalidation";

function makeQueryClient() {
  const queryClient: QueryClient = new QueryClient({
    // Any write may change a tag (and who set it); refresh the open "who tagged this" views.
    // A write tagged KNOWLEDGE_MUTATION (merge, resolve, new edge, group...) refreshes every
    // view built from entities and their edges, the graph included.
    mutationCache: new MutationCache({
      onSuccess: (_data, _variables, _context, mutation) => {
        queryClient.invalidateQueries({ queryKey: ["tags"] });
        if (mutation.meta?.invalidates === "knowledge") invalidateKnowledge(queryClient);
      },
    }),
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: false,
        staleTime: 1000 * 60 * 5, // 5 minutes
        // A missing / forbidden / signed-out read won't fix itself: no retry, and throwing the
        // interrupt during render shows not-found.tsx / forbidden.tsx / unauthorized.tsx.
        retry: (failureCount, error) => failureCount < 1 && !isPageInterrupt(error),
        throwOnError: isPageInterrupt,
      },
    },
  });
  return queryClient;
}

let browserQueryClient: QueryClient | undefined;

function getQueryClient() {
  // Keep server requests isolated and preserve the browser cache across renders.
  if (typeof window === "undefined") return makeQueryClient();
  browserQueryClient ??= makeQueryClient();
  return browserQueryClient;
}

export function ReactQueryProvider({ children }: { children: React.ReactNode }) {
  const queryClient = getQueryClient();

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
