"use client";

import type { PromptInputMessage } from "@/components/ai-elements/prompt-input";
import { PageLoading } from "@/components/page-loading";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ApiKeyDialog } from "@/features/chat/components/api-key-dialog";
import AIStackTrace from "@/components/kokonutui/ai-stack-trace";
import { LocalModelSwitch } from "@/features/chat/components/local-model-switch";
import { ChatInput } from "@/features/chat/components/chat-input";
import { parsePythonTraceback } from "@/features/chat/lib/traceback";
import type { AskUserAnswer } from "@/features/chat/components/ask-user-card";
import type { PlanAnswer } from "@/features/chat/components/plan-card";
import { ChatMessages } from "@/features/chat/components/chat-messages";
import { RelevantSourcesBar } from "@/features/chat/components/relevant-sources-bar";
import { sessionChat, useRelevanceJudgments } from "@/features/chat/hooks/use-session-chat";
import { citationKey, type ChatCitation, type Relevance } from "@/features/chat/types";
// Import both hooks from your store file
import { useChatStoreHydrated } from "@/features/chat/hooks/use-chat-store";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { useFile } from "@/features/files/api";
import { FileViewerDialog } from "@/features/files/components/file-viewer-dialog";
import type { FileBrowserItem, FileLocationTarget } from "@/features/files/types";
import { useChatRequest } from "@/features/chat/hooks/use-chat-request";
import { useModelOptions } from "@/features/chat/hooks/use-model-options";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { useChat } from "@ai-sdk/react";
import type { FileUIPart, UIMessage } from "ai";
import { readHandoff, type SearchHandoff } from "@/features/global-search/handoff";
import { MessageSquareIcon } from "lucide-react";
import { useState } from "react";

// Matches the backend's TRACE_MARKER in api/routes/chat.py -- splits a message's short
// summary from the full traceback appended after it, so the trace can render collapsed.
const TRACE_MARKER = "---TRACEBACK---";

const LOCAL_MODEL_OFF = {
  off: "The assistant is off. Turn it on at the top of the page to chat.",
  starting: "The assistant is starting. This can take a few minutes.",
  processing: "The assistant is off while files are being processed.",
};

function splitErrorTrace(message: string): { summary: string; trace?: string } {
  const index = message.indexOf(TRACE_MARKER);
  if (index === -1) return { summary: message };
  return {
    summary: message.slice(0, index).trim(),
    trace: message.slice(index + TRACE_MARKER.length).trim(),
  };
}

/** A search question + its AI answer (with its sources as links), as the first two chat turns. */
function searchConversation(handoff: SearchHandoff): UIMessage[] {
  const sources = (handoff.citations ?? [])
    .map((citation, index) => `${index + 1}. [${citation.title}](/files/${citation.fileId})`)
    .join("\n");
  const answer = [handoff.answer ?? "", sources && `Sources:\n${sources}`].filter(Boolean).join("\n\n");
  return [
    { id: "search-question", role: "user", parts: [{ type: "text", text: handoff.query }] },
    { id: "search-answer", role: "assistant", parts: [{ type: "text", text: answer }] },
  ];
}

export default function ChatPage() {
  // The shared selection, or the datasets of the search this chat was opened from.
  const [handoff] = useState(() => readHandoff("chat"));
  const scope = useDatasetScope(handoff?.datasetIds, { startWithAll: handoff?.datasetIds?.length === 0 });
  const { datasetIds, setDatasetIds } = scope;
  // The analyst's judgments on sources this conversation, by `citationKey`; sent with every message.
  const { judgments, setJudgments } = useRelevanceJudgments();
  const judge = (citation: ChatCitation, relevance: Relevance | null) =>
    setJudgments((current) => {
      const { [citationKey(citation)]: _previous, ...rest } = current;
      return relevance
        ? {
            ...rest,
            [citationKey(citation)]: { relevance, displayName: citation.displayName, fileId: citation.fileId },
          }
        : rest;
    });
  const judged = Object.values(judgments);
  const relevantSources = judged.filter((source) => source.relevance === "relevant");
  const { labelFor } = useModelOptions();
  const isStoreHydrated = useChatStoreHydrated(); // Reusable hydration state
  const [keyDialogOpen, setKeyDialogOpen] = useState(false);
  const [openCitation, setOpenCitation] = useState<ChatCitation | null>(null);
  const [previewPrompt, setPreviewPrompt] = useState<string | null>(null);
  // Navigable citations (person/dataset/entity) are <Link>s that route on their own;
  // this only ever receives passage citations, which open the file viewer at the span.
  const handleOpenCitation = (citation: ChatCitation) => {
    if (citation.fileId) setOpenCitation(citation);
  };
  const { data: citationFile } = useFile(openCitation?.fileId);
  const citationBrowserItem: FileBrowserItem | null = citationFile ? { ...citationFile, type: "file" } : null;
  const citationLocationTarget: FileLocationTarget | undefined = openCitation
    ? {
        pageNumber: openCitation.pageNumber,
        startOffset: openCitation.startOffset,
        endOffset: openCitation.endOffset,
      }
    : undefined;

  // The server runs the agent with its own configured key (LLM__* env vars); a key kept in the browser is
  // needed only when the server has none for the selected model.
  const { model, provider: currentProvider, needsClientKey, localModelOff, canSend, requestOptions } = useChatRequest();

  // This tab's conversation (kept when the page is left); "Continue in chat" from search starts a new
  // one from the question and its AI answer.
  const [chat] = useState(() => sessionChat(handoff?.answer !== undefined ? searchConversation(handoff) : undefined));
  const initialDraft =
    handoff && handoff.answer === undefined && !handoff.isSent
      ? { text: handoff.query, files: handoff.files ?? [] }
      : null;

  const { messages, sendMessage, setMessages, stop, status, error, clearError, addToolOutput } = useChat({ chat });

  const isLoading = status === "submitted" || status === "streaming";
  const lastMessage = messages[messages.length - 1];
  const showLoadingIndicator = isLoading && lastMessage?.role !== "assistant";

  // An answered `ask_user` completes the turn's tool calls: send it back (with this page's
  // settings) so the agent resumes.
  const answerTool = async (tool: "ask_user" | "plan", toolCallId: string, answer: AskUserAnswer | PlanAnswer) => {
    await addToolOutput({ tool, toolCallId, output: answer });
    sendMessage(undefined, requestOptions(datasetIds, judged));
  };

  const handleSubmit = (message: PromptInputMessage) => {
    if (!canSend) return;
    clearError();

    sendMessage({ text: message.text, files: message.files }, requestOptions(datasetIds, judged));
  };

  const handleRegenerate = () => {
    if (!canSend) return;

    const lastUserIndex = [...messages].reverse().findIndex((m) => m.role === "user");
    if (lastUserIndex === -1) return;

    const userMessage = [...messages].reverse()[lastUserIndex];
    const text = userMessage.parts
      .filter((p): p is { type: "text"; text: string } => p.type === "text")
      .map((p) => p.text)
      .join("");
    const files = userMessage.parts.filter((p): p is FileUIPart => p.type === "file");

    if (!text && files.length === 0) return;

    clearError();
    // Drop the last user message too -- sendMessage re-appends it.
    setMessages(messages.slice(0, messages.length - lastUserIndex - 1));
    sendMessage({ text, files }, requestOptions(datasetIds, judged));
  };

  const handleClear = () => {
    stop();
    setMessages([]);
    setJudgments(() => ({}));
    clearError();
  };

  // Asking before the selection is known would search every dataset.
  if (scope.isPending) return <PageLoading />;
  return (
    <div className="flex h-full w-full flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-sidebar/85 px-4 backdrop-blur-xl">
        <SidebarTrigger className="h-9 w-9 text-muted-foreground hover:text-primary" />
        <div className="flex flex-col">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Assistant</span>
          <span className="flex items-center gap-1.5 font-mono text-xs text-primary/80">
            <MessageSquareIcon className="h-3 w-3" />
            {labelFor(model)}
            {datasetIds.length > 0 && <span className="text-muted-foreground">· scoped</span>}
          </span>
        </div>
        <div className="ml-auto flex items-center gap-3">
          <LocalModelSwitch />
          {messages.length > 0 && (
            <button
              type="button"
              onClick={handleClear}
              className="rounded-md px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
            >
              New chat
            </button>
          )}
        </div>
      </header>

      {/* ChatMessages' StickToBottom is the scroller (keeps the stream pinned to the bottom). */}
      <div className="min-h-0 flex-1">
        <ChatMessages
          messages={messages}
          onRegenerate={handleRegenerate}
          onOpenCitation={handleOpenCitation}
          showThinking={showLoadingIndicator}
          running={isLoading}
          onExamplePrompt={(text) => {
            setPreviewPrompt(null);
            handleSubmit({ text, files: [] });
          }}
          onPreviewPrompt={setPreviewPrompt}
          onAnswerTool={answerTool}
          judgments={Object.fromEntries(Object.entries(judgments).map(([key, source]) => [key, source.relevance]))}
          onJudge={judge}
        />
      </div>

      <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pb-4">
        {/* Reusable hook guards this to ensure zero flashes */}
        {isStoreHydrated && needsClientKey && (
          <Alert variant="destructive" className="mb-2 mt-4">
            <AlertDescription className="flex items-center justify-between">
              <span>
                No API key available for {currentProvider}. Pick a model the server has a key for, or add your own.
              </span>
              <button
                type="button"
                onClick={() => setKeyDialogOpen(true)}
                className="underline hover:no-underline text-xs ml-4 shrink-0"
              >
                Add key
              </button>
            </AlertDescription>
          </Alert>
        )}

        {localModelOff && (
          <Alert className="mb-2 mt-4">
            <AlertDescription>{LOCAL_MODEL_OFF[localModelOff]}</AlertDescription>
          </Alert>
        )}

        {error &&
          (() => {
            const { summary, trace } = splitErrorTrace(error.message ?? "Something went wrong.");
            const parsed = trace ? parsePythonTraceback(trace) : { frames: [] };
            return (
              <AIStackTrace
                className="mt-4 mb-2 max-w-none"
                title="The assistant stopped"
                error={{ name: parsed.name ?? "Error", message: summary }}
                frames={parsed.frames}
                onRetry={handleRegenerate}
                onDismiss={clearError}
              />
            );
          })()}

        <ApiKeyDialog open={keyDialogOpen} onOpenChange={setKeyDialogOpen} />

        <FileViewerDialog
          file={citationBrowserItem}
          isOpen={!!openCitation}
          onOpenChange={(open) => {
            if (!open) setOpenCitation(null);
          }}
          hasNext={false}
          hasPrev={false}
          locationTarget={citationLocationTarget}
        />

        <RelevantSourcesBar sources={relevantSources} onClear={() => setJudgments(() => ({}))} />
        <ChatInput
          status={status}
          preview={messages.length === 0 ? previewPrompt : null}
          initialDraft={initialDraft}
          onSubmit={handleSubmit}
          onStop={stop}
          onClear={handleClear}
          messages={messages}
          datasetIds={datasetIds}
          onDatasetIdsChange={setDatasetIds}
        />
      </div>
    </div>
  );
}
