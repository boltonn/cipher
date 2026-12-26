import type { Dataset } from "@/features/datasets/types";
import { apiClient } from "@/lib/api-client";
import type { DriveListing, StartRequest, StartStatus } from "./types";

export const startService = {
  getStatus: async (): Promise<StartStatus> => {
    const { data } = await apiClient.get<StartStatus>("/start/status", { suppressErrorToast: true });
    return data;
  },
  listFolder: async (path: string | undefined): Promise<DriveListing> => {
    const { data } = await apiClient.get<DriveListing>("/start/folders", {
      params: { path },
      suppressErrorToast: true,
    });
    return data;
  },
  begin: async (request: StartRequest): Promise<Dataset> => {
    const { data } = await apiClient.post<Dataset>("/start", request);
    return data;
  },
  checkComputer: async (): Promise<void> => {
    await apiClient.post("/start/computer-check");
  },
  stopCheck: async (): Promise<void> => {
    await apiClient.delete("/start/computer-check");
  },
};
