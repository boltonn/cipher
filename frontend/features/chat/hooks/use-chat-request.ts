import { useAgentConfig, useLocalModel } from "../api";
import type { JudgedSource } from "../types";
import { useChatStore } from "./use-chat-store";
import { useModelOptions } from "./use-model-options";

/** The chat's model and key, and what goes with every message; shared by the chat page and "Ask AI" in search. */
export function useChatRequest() {
  const { keys, model: storedModel, autonomy } = useChatStore();
  const { effectiveModel } = useModelOptions();
  const { data: agentConfig } = useAgentConfig();
  const { data: localModel } = useLocalModel();
  const model = effectiveModel(storedModel);
  const provider = model.split(":")[0];
  const isLocal = provider === "local"; // an unauthenticated on-machine server
  const hasServerKey = agentConfig?.models.find((option) => option.id === model)?.hasKey ?? false;
  // A browser key goes out only when the server has none: a stale one would shadow the working server key.
  const apiKey = isLocal || hasServerKey ? undefined : keys[provider] || undefined;

  const requestOptions = (datasetIds: string[], judged: JudgedSource[] = []) => {
    const sources = (relevance: JudgedSource["relevance"]) =>
      judged
        .filter((source) => source.relevance === relevance)
        .map(({ displayName, fileId }) => ({ displayName, fileId }));
    return {
      headers: apiKey ? { "x-api-key": apiKey } : undefined,
      body: {
        model,
        datasetIds,
        autonomy,
        relevance: judged.length ? { relevant: sources("relevant"), notRelevant: sources("notRelevant") } : undefined,
      },
    };
  };

  const needsClientKey = !isLocal && !hasServerKey && !apiKey;
  /** Why the local model can't answer now, if it can't. */
  const localModelOff = isLocal && localModel && localModel.state !== "on" ? localModel.state : undefined;

  return { model, provider, needsClientKey, localModelOff, canSend: !needsClientKey && !localModelOff, requestOptions };
}
