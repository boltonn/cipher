import { startService } from "@/features/start/api";
import type { StartStatus } from "@/features/start/types";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

const startKeys = {
  status: ["start", "status"] as const,
  folder: (path: string | undefined) => ["start", "folder", path ?? null] as const,
};

/** On the bootable drive with nothing processed yet: every page in the menu would be empty. */
const isFirstRun = (status: StartStatus | undefined) => !!status?.isAvailable && !status.hasResults;

/** Whether to leave the left menu out. Always false on a normal install. */
export function useIsMenuHidden() {
  return isFirstRun(useStartStatus().data);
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
