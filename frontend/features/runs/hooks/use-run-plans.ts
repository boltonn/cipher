import { runService } from "@/features/runs/api";
import type { RunPlan, RunPlanCreate } from "@/features/runs/types";
import { LIVE, WAITING } from "@/features/runs/utils";
import { queryOptions, useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

export const runKeys = {
  all: ["run-plans"] as const,
  dataset: (datasetId: string) => ["run-plans", datasetId] as const,
};

const isActive = (plans: RunPlan[] | undefined) =>
  plans?.some((plan) => plan.steps.some((step) => LIVE.includes(step.status) || WAITING.includes(step.status))) ??
  false;

const plansQuery = (datasetId: string) =>
  queryOptions({
    queryKey: runKeys.dataset(datasetId),
    queryFn: () => runService.listPlans(datasetId),
    refetchInterval: (query) => (isActive(query.state.data) ? 2_000 : false),
  });

/** A dataset's recent plans; polls every 2 s while a step is queued or running. */
export const useRunPlans = (datasetId: string) => useQuery(plansQuery(datasetId));

/** The recent plans of several datasets, in the order given; undefined until all of them have loaded. */
export function useRunPlansOfAll(datasetIds: string[]) {
  const queries = useQueries({ queries: datasetIds.map(plansQuery) });
  return queries.some((query) => query.isPending) ? undefined : queries.map((query) => query.data ?? []);
}

/** Admin plan actions; each refreshes the plans and the pipeline's progress when it lands. */
export function useRunPlanActions() {
  const client = useQueryClient();
  const refresh = () => {
    client.invalidateQueries({ queryKey: runKeys.all });
    client.invalidateQueries({ queryKey: ["datasets"] });
  };
  return {
    create: useMutation({ mutationFn: (plan: RunPlanCreate) => runService.createPlan(plan), onSuccess: refresh }),
    cancelPlan: useMutation({ mutationFn: runService.cancelPlan, onSuccess: refresh }),
    requeuePlan: useMutation({ mutationFn: runService.requeuePlan, onSuccess: refresh }),
    cancelRun: useMutation({ mutationFn: runService.cancelRun, onSuccess: refresh }),
    requeueRun: useMutation({ mutationFn: runService.requeueRun, onSuccess: refresh }),
  };
}
