import { useEffect, useState } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { ChatAutonomy } from "../types";

interface ChatStore {
  keys: Record<string, string>;
  model: string;
  autonomy: ChatAutonomy;
  setKey: (provider: string, key: string) => void;
  setModel: (model: string) => void;
  setAutonomy: (autonomy: ChatAutonomy) => void;
}

// The server holds a key for this one out of the box (LLM__* env vars); other
// providers need a key added in the model settings popover.
const DEFAULT_MODEL = "google:gemini-2.5-flash";

export const useChatStore = create<ChatStore>()(
  persist(
    (set) => ({
      keys: {},
      model: DEFAULT_MODEL,
      autonomy: "guided",
      setKey: (provider, key) => set((s) => ({ keys: { ...s.keys, [provider]: key } })),
      setModel: (model) => set({ model }),
      setAutonomy: (autonomy) => set({ autonomy }),
    }),
    {
      name: "chat-config",
      version: 3,
      // v0 shipped a hardcoded OpenAI default that has no server key; move those
      // installs (that never explicitly picked it) onto the server-backed default.
      migrate: (persisted, version) => {
        const state = persisted as ChatStore & { datasetId?: string; datasetIds?: string[] };
        if (version === 0 && state?.model === "openai:gpt-4o-mini") {
          state.model = DEFAULT_MODEL;
        }
        // Before v3 chat kept its own datasets; it now uses the app's shared selection.
        delete state.datasetId;
        delete state.datasetIds;
        return state;
      },
    }
  )
);

// Reusable hook to safe-guard against local-storage flashes/hydration mismatches
export function useChatStoreHydrated() {
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    // Check if it already finished or listen to when it finishes
    const checkHydration = () => setHydrated(useChatStore.persist.hasHydrated());

    checkHydration();

    const unsubFinish = useChatStore.persist.onFinishHydration(checkHydration);
    return () => unsubFinish();
  }, []);

  return hydrated;
}
