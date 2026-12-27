import { apiClient } from "@/lib/api-client";
import type { RunPlan, RunPlanCreate } from "./types";

export const runService = {
  listPlans: async (datasetId: string): Promise<RunPlan[]> => {
    const { data } = await apiClient.get<RunPlan[]>("/runs/plans", { params: { datasetId } });
    return data;
  },
  createPlan: async (plan: RunPlanCreate): Promise<RunPlan> => {
    const { data } = await apiClient.post<RunPlan>("/runs/plans", plan);
    return data;
  },
  cancelPlan: async (planId: string): Promise<void> => {
    await apiClient.post(`/runs/plans/${planId}/cancel`);
  },
  /** Queue everything in it that didn't complete again; each step goes on with its undone files. */
  requeuePlan: async (planId: string): Promise<void> => {
    await apiClient.post(`/runs/plans/${planId}/requeue`);
  },
  cancelRun: async (runId: string): Promise<void> => {
    await apiClient.post(`/runs/${runId}/cancel`);
  },
  requeueRun: async (runId: string): Promise<void> => {
    await apiClient.post(`/runs/${runId}/requeue`);
  },
};
