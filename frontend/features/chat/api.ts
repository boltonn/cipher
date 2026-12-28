import { apiClient } from "@/lib/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

/** Mirrors backend `cipher/schemas/llm.py::ModelOption`. */
export interface ChatModelOption {
  id: string;
  provider: string;
  label: string;
  /** The server can authenticate this model with its own key -- no client key needed. */
  hasKey: boolean;
}

/** Mirrors backend `cipher/schemas/llm.py::AgentConfig` (GET /chat/config). */
export interface AgentConfig {
  hasServerKey: boolean;
  models: ChatModelOption[];
  defaultModelId: string;
}

/** Which models the server already holds an API key for, so the UI only prompts when it must. */
export function useAgentConfig() {
  return useQuery({
    queryKey: ["chat", "config"],
    queryFn: async () => {
      const { data } = await apiClient.get<AgentConfig>("/chat/config", {
        suppressErrorToast: true,
      });
      return data;
    },
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** Mirrors backend `LocalLlmStatus` (GET /chat/local-model). */
export interface LocalModelStatus {
  /** The model shares the pipeline's GPU, so it is turned on and off by hand. */
  isSwitchable: boolean;
  state: "on" | "starting" | "off" | "processing";
}

const localModelKey = ["chat", "local-model"];

/** Whether the local model can answer; polled only where it shares a GPU with processing. */
export function useLocalModel() {
  return useQuery({
    queryKey: localModelKey,
    queryFn: async () => (await apiClient.get<LocalModelStatus>("/chat/local-model")).data,
    refetchInterval: (query) => (query.state.data?.isSwitchable ? 5_000 : false),
  });
}

/** Admin: turn the local model on or off. */
export function useSwitchLocalModel() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (isOn: boolean) => (await apiClient.put<LocalModelStatus>("/chat/local-model", { isOn })).data,
    onSuccess: (status) => client.setQueryData(localModelKey, status),
  });
}
