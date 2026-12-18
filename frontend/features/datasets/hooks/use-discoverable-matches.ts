"use client";

import type { DiscoverableCheck } from "@/features/datasets/components/dataset-multi-select-combobox";
import type { DiscoverableMatches } from "@/features/datasets/types";
import { useQuery, type QueryKey } from "@tanstack/react-query";
import { useState } from "react";

interface DiscoverableQueryOptions {
  queryKey: QueryKey;
  queryFn: () => Promise<DiscoverableMatches>;
  /** Whether to ask now: the option is on and the page's own results have loaded. */
  enabled: boolean;
}

/** The lazy check behind "All discoverable datasets", for a component that doesn't own the picker. */
export function useDiscoverableQuery({ queryKey, queryFn, enabled }: DiscoverableQueryOptions) {
  const query = useQuery({ queryKey: ["discoverable", ...queryKey], queryFn, enabled, staleTime: 60_000 });
  return { discoverableMatches: enabled ? query.data : undefined, isChecking: enabled && query.isFetching };
}

/**
 * The "All discoverable datasets" option of a page's dataset picker and the check behind it:
 * off by default, and when on, asked only once `canCheck` (the page's own results have loaded).
 */
export function useDiscoverableMatches({
  queryKey,
  queryFn,
  canCheck,
}: Omit<DiscoverableQueryOptions, "enabled"> & { canCheck: boolean }) {
  const [isOn, setIsOn] = useState(false);
  const { discoverableMatches, isChecking } = useDiscoverableQuery({ queryKey, queryFn, enabled: isOn && canCheck });
  const discoverableCheck: DiscoverableCheck = {
    isOn,
    onChange: setIsOn,
    matchedIds: discoverableMatches?.datasets.map((dataset) => dataset.datasetId),
  };
  return { discoverableMatches, isChecking, discoverableCheck };
}
