import { useDatasetsList } from "@/features/datasets/api";
import type { DatasetRequest } from "@/features/datasets/types";
import { useRunPlansOfAll } from "@/features/runs/hooks/use-run-plans";
import { startService } from "@/features/start/api";
import type { StartStatus } from "@/features/start/types";
import { useIsAdmin, useMe } from "@/features/users/hooks/use-me";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname } from "next/navigation";

const startKeys = {
  status: ["start", "status"] as const,
  folder: (path: string | undefined) => ["start", "folder", path ?? null] as const,
  summary: (path: string | undefined) => ["start", "summary", path ?? null] as const,
};

/** On the bootable drive with nothing processed yet: every page in the menu would be empty. */
const isFirstRun = (status: StartStatus | undefined) => !!status?.isAvailable && !status.hasResults;

/** Whether datasets are processed on this computer, from the drives connected to it. Undefined until that is known. */
export function useIsLaptop(): boolean | undefined {
  const { isPending } = useMe();
  const { data: status, isLoading } = useStartStatus();
  return isPending || isLoading ? undefined : !!status?.isAvailable;
}

/** Whether to leave the left menu out: on the bootable drive until there is something to look at. */
export function useIsMenuHidden() {
  const { data: status } = useStartStatus();
  const isHome = usePathname() === "/";
  const isLaptop = useIsLaptop();
  return isLaptop === undefined ? isHome : isFirstRun(status);
}

/** The name of the sample files' dataset, which exists while a system check runs. */
const SYSTEM_CHECK = "System check";

/** A page of datasets and, on a laptop, the runs their status comes from, by dataset. */
export function useDatasetsWithRuns(request: DatasetRequest, { enabled = true }: { enabled?: boolean } = {}) {
  const { data: status } = useStartStatus();
  const isLaptop = !!status?.isAvailable;
  const { data, isFetching } = useDatasetsList(request, { enabled, isLive: isLaptop });
  const datasets = data?.data.filter((dataset) => dataset.name !== SYSTEM_CHECK) ?? [];
  const processed = isLaptop ? datasets.filter((dataset) => dataset.kind === "files") : [];
  const runs = useRunPlansOfAll(processed.map((dataset) => dataset.id));
  return {
    datasets,
    total: data ? data.total - (data.data.length - datasets.length) : 0,
    plans: isLaptop && runs ? new Map(processed.map(({ id }, index) => [id, runs[index]])) : undefined,
    isPending: !data || !runs,
    isFetching,
  };
}

/** This computer and its latest check; polls while the check runs. */
export function useStartStatus() {
  const isAdmin = useIsAdmin();
  return useQuery({
    queryKey: startKeys.status,
    queryFn: startService.getStatus,
    enabled: isAdmin,
    staleTime: 30_000,
    refetchInterval: (query) => {
      const status = query.state.data;
      if (status?.isChecking) return 2_000;
      return status?.isOnBattery || isFirstRun(status) ? 5_000 : false;
    },
  });
}

/** One folder on the plugged-in drives; the list of drives refreshes itself, so a new one just appears. */
export function useDriveFolder(path: string | undefined) {
  return useQuery({
    queryKey: startKeys.folder(path),
    queryFn: () => startService.listFolder(path),
    retry: false,
    refetchInterval: path ? false : 3_000,
  });
}

/** What a folder holds, counted through every folder inside it. */
export function useDriveSummary(path: string | undefined) {
  return useQuery({
    queryKey: startKeys.summary(path),
    queryFn: () => startService.summarizeFolder(path as string),
    enabled: !!path,
    retry: false,
    staleTime: 60_000,
  });
}

export function useStartActions() {
  const client = useQueryClient();
  const refreshStatus = () => client.invalidateQueries({ queryKey: startKeys.status });
  return {
    checkComputer: useMutation({ mutationFn: startService.checkComputer, onSettled: refreshStatus }),
    stopCheck: useMutation({ mutationFn: startService.stopCheck, onSettled: refreshStatus }),
    begin: useMutation({
      mutationFn: startService.begin,
      onSuccess: () => {
        client.invalidateQueries({ queryKey: ["datasets"] });
        client.invalidateQueries({ queryKey: ["users"] });
      },
    }),
  };
}
