import { useChatRequest } from "@/features/chat/hooks/use-chat-request";
import { sessionChat, useRelevanceJudgments } from "@/features/chat/hooks/use-session-chat";
import { useRouter } from "next/navigation";
import { dropHandoff, handOff } from "../handoff";

/** Take the search box to Chat: a question is asked right away; with a file, it waits in the composer to be finished. */
export function useAskAi(datasetIds: string[]) {
  const router = useRouter();
  const { needsClientKey, requestOptions } = useChatRequest();
  const setJudgments = useRelevanceJudgments((state) => state.setJudgments);

  return (question: string, files: File[] = []) => {
    const text = question.trim();
    dropHandoff();
    if (text || files.length) {
      setJudgments(() => ({}));
      const chat = sessionChat([]);
      const isSent = !files.length && !needsClientKey;
      handOff({ target: "chat", query: text, datasetIds, files, isSent });
      if (isSent) void chat.sendMessage({ text }, requestOptions(datasetIds));
    }
    router.push("/chat");
  };
}
