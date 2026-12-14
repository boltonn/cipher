import { apiClient } from "@/lib/api-client";
import { useQuery } from "@tanstack/react-query";
import { attachmentKey, MAX_ATTACHMENT_BYTES, mediaTypeOf } from "../lib/attachments";
import type { AttachmentReading } from "../types";
import { useChatStore } from "./use-chat-store";
import { useModelOptions } from "./use-model-options";

/** The chat's model as sent with a message (a stale stored pick becomes the server default). */
export function useChatModel(): string {
  const storedModel = useChatStore((state) => state.model);
  return useModelOptions().effectiveModel(storedModel);
}

/**
 * What chat will read from a file picked for a message: its filetype, length, scanned pages, and how much the
 * chat's model gets with the message. The server caches the reading, so the message that follows doesn't read
 * it again. Off for files too large to send.
 */
export function useAttachmentReading(file: File) {
  const model = useChatModel();
  return useQuery({
    queryKey: attachmentKey(file, model),
    queryFn: async () => {
      const form = new FormData();
      form.append("file", new Blob([file], { type: mediaTypeOf(file) }), file.name);
      form.append("model", model);
      const { data } = await apiClient.post<AttachmentReading>("/chat/attachments/preview", form, {
        headers: { "Content-Type": "multipart/form-data" },
        suppressErrorToast: true,
      });
      return data;
    },
    enabled: file.size <= MAX_ATTACHMENT_BYTES,
    staleTime: Infinity,
    placeholderData: (previous) => previous,
    retry: false,
  });
}
