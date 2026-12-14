"use client";

import { ConversationDownload } from "@/components/ai-elements/conversation";
import type { PromptInputMessage } from "@/components/ai-elements/prompt-input";
import AIPrompt, { type PromptModel } from "@/components/kokonutui/ai-prompt";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { DatasetMultiSelectCombobox } from "@/features/datasets/components/dataset-multi-select-combobox";
import { DatasetUploadDialog } from "@/features/datasets/components/dataset-upload-dialog";
import { ChatGptIcon, GoogleGeminiIcon, LaptopIcon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import { useQueryClient } from "@tanstack/react-query";
import type { ChatStatus, UIMessage } from "ai";
import { Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAgentConfig } from "../api";
import { useChatStore } from "../hooks/use-chat-store";
import { useModelOptions } from "../hooks/use-model-options";
import { ATTACHMENT_ACCEPT, attachmentKey, toFileParts } from "../lib/attachments";
import type { AttachmentReading } from "../types";
import { AttachmentIcon, AttachmentReadingLine } from "./attachment-reading";
import { ApiKeyPopover } from "./api-key-popover";
import { AutonomyToggle } from "./autonomy-toggle";

/** Provider marks for the model menu. Claude models get Kokonut's own Claude mark. */
const PROVIDER_ICONS: Record<string, IconSvgElement> = {
  openai: ChatGptIcon,
  google: GoogleGeminiIcon,
  local: LaptopIcon,
};

const toolButton =
  "flex size-8 shrink-0 items-center justify-center rounded-full text-foreground/70 transition-colors duration-150 hover:bg-foreground/5 hover:text-foreground";

interface ChatInputProps {
  status: ChatStatus;
  messages: UIMessage[];
  datasetIds: string[];
  onDatasetIdsChange: (datasetIds: string[]) => void;
  onSubmit: (message: PromptInputMessage) => void;
  onStop: () => void;
  onClear: () => void;
  /** A starting question under the pointer, previewed in the empty box. */
  preview?: string | null;
}

/** The chat composer: Kokonut's AI Prompt with CIPHER's controls in its bottom row. */
export function ChatInput({
  status,
  messages,
  datasetIds,
  onDatasetIdsChange,
  onSubmit,
  onStop,
  onClear,
  preview = null,
}: ChatInputProps) {
  const storedModel = useChatStore((state) => state.model);
  const setModel = useChatStore((state) => state.setModel);
  const { options, effectiveModel } = useModelOptions();
  const { data: agentConfig } = useAgentConfig();
  const model = effectiveModel(storedModel);
  const queryClient = useQueryClient();
  const [datasetFiles, setDatasetFiles] = useState<File[] | null>(null);
  const readingOf = (file: File) => queryClient.getQueryData<AttachmentReading>(attachmentKey(file, model));

  const describe = (id: string, provider: string) => {
    if (provider === "local") return "Runs on this machine";
    return agentConfig?.models.find((m) => m.id === id)?.hasKey ? "Uses the server's key" : "Needs an API key";
  };
  const models: PromptModel[] = options.map((option) => ({
    name: option.label,
    description: describe(option.id, option.provider),
    icon: PROVIDER_ICONS[option.provider] && <HugeiconsIcon icon={PROVIDER_ICONS[option.provider]} />,
  }));
  const idFor = (name: string) => options.find((option) => option.label === name)?.id;

  return (
    <>
      <AIPrompt
        className="max-w-none py-0"
        placeholder="Ask something..."
        preview={preview}
        headerText=""
        commands={[]}
        accept={ATTACHMENT_ACCEPT}
        attachmentIcon={(file) => (file.type.startsWith("image/") ? undefined : <AttachmentIcon file={file} />)}
        attachmentDetail={(file) => (
          <AttachmentReadingLine file={file} onAddAsDataset={(picked) => setDatasetFiles([picked])} />
        )}
        models={models}
        model={options.find((option) => option.id === model)?.label ?? model}
        onModelChange={(picked) => {
          const id = idFor(picked.name);
          if (id) setModel(id);
        }}
        busy={status === "submitted" || status === "streaming"}
        onSubmit={(text, _model, { files }) => {
          void toFileParts(files, readingOf).then(({ parts, leftOut }) => {
            if (leftOut.length > 0) {
              toast.error(`Left out ${leftOut.join(", ")}: chat can't read it. Add it as a dataset instead.`);
            }
            onSubmit({ text, files: parts });
          });
        }}
        onStop={onStop}
        tools={
          <>
            <ApiKeyPopover />
            <AutonomyToggle />
            <DatasetMultiSelectCombobox
              compact
              value={datasetIds}
              onChange={onDatasetIdsChange}
              placeholder="All my datasets"
              className="w-44"
              triggerClassName="h-7"
            />
            {messages.length > 0 && (
              <ConversationDownload
                messages={messages}
                variant="ghost"
                size="sm"
                aria-label="Download conversation"
                className="static size-8 rounded-full p-0 text-foreground/70 hover:bg-foreground/5 hover:text-foreground dark:bg-transparent dark:hover:bg-foreground/5"
              />
            )}
            {messages.length > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button type="button" aria-label="Clear chat" className={toolButton} onClick={onClear}>
                    <Trash2Icon className="size-3.5" />
                  </button>
                </TooltipTrigger>
                <TooltipContent>Clear chat</TooltipContent>
              </Tooltip>
            )}
          </>
        }
      />
      <DatasetUploadDialog
        files={datasetFiles ?? []}
        isOpen={datasetFiles !== null}
        onOpenChange={(open) => !open && setDatasetFiles(null)}
      />
    </>
  );
}
