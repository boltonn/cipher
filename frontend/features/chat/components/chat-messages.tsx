"use client";

import { Confirmation, ConfirmationRequest, ConfirmationTitle } from "@/components/ai-elements/confirmation";
import { Conversation, ConversationContent, ConversationScrollButton } from "@/components/ai-elements/conversation";
import { Message, MessageContent, MessageResponse } from "@/components/ai-elements/message";
import { Source, Sources, SourcesContent, SourcesTrigger } from "@/components/ai-elements/sources";
import type { ToolPart } from "@/components/ai-elements/tool";
import type { UIMessage, UIMessagePart, UIDataTypes, UITools } from "ai";
import { ArrowUpRightIcon } from "lucide-react";
import { AskUserCard, type AskUserAnswer, type AskUserInput } from "./ask-user-card";
import { asCitationList } from "../lib/tool-output";
import { AgentActivity, toolNameOf, type ActivityPart } from "./agent-activity";
import { PlanCard, type PlanAnswer } from "./plan-card";
import { CitedAnswer } from "./cited-answer";
import { citationKey, type ChatCitation, type Relevance } from "../types";
import { SearchSummary, type SearchRun } from "./search-summary";
import { ChatMessageActions } from "./chat-message-actions";
import { Citations } from "./citations";

interface ChatMessagesProps {
  messages: UIMessage[];
  onRegenerate: () => void;
  /** Called when a citation card is clicked -- opens the cited file at that location. */
  onOpenCitation: (citation: ChatCitation) => void;
  /** Renders the "thinking" indicator at the end of the thread (before the reply has started). */
  showThinking?: boolean;
  /** The agent is working on the last message. */
  running?: boolean;
  /** Send one of the starter prompts shown on the empty thread. */
  onExamplePrompt?: (text: string) => void;
  /** Answer a tool that waits for the analyst (`ask_user`, `plan`); the run resumes with it. */
  onAnswerTool: (tool: "ask_user" | "plan", toolCallId: string, answer: AskUserAnswer | PlanAnswer) => void;
  /** The analyst's judgments on sources, by `citationKey`. */
  judgments: Record<string, Relevance>;
  onJudge: (citation: ChatCitation, relevance: Relevance | null) => void;
}

const EXAMPLE_PROMPTS = [
  "Summarize what this dataset contains.",
  "Who are the people mentioned most often?",
  "Find messages about travel or meetings.",
];

function isToolPart(part: UIMessagePart<UIDataTypes, UITools>): part is ToolPart {
  return part.type === "dynamic-tool" || part.type.startsWith("tool-");
}

/** Tools whose citations are lookup candidates, not evidence -- shown only when nothing else cited. */
const LOOKUP_TOOLS = new Set(["search_entity", "describe_data"]);

type MessagePart = UIMessagePart<UIDataTypes, UITools>;

/** Tools that wait for the analyst get their own card rather than a row in the activity list. */
const STANDALONE_TOOLS = new Set(["ask_user", "plan"]);

/** A run of tool calls and reasoning shown as one list, or a part shown on its own. */
type Segment =
  | { kind: "activity"; start: number; parts: ActivityPart[] }
  | { kind: "part"; index: number; part: MessagePart };

/** Tool calls and reasoning go in the activity list; questions and approvals stand on their own. */
function isActivity(part: MessagePart): part is ActivityPart {
  if (part.type === "reasoning") return true;
  return isToolPart(part) && !STANDALONE_TOOLS.has(toolNameOf(part)) && part.state !== "approval-requested";
}

function segmentParts(parts: MessagePart[]): Segment[] {
  const segments: Segment[] = [];
  parts.forEach((part, index) => {
    if (part.type === "step-start" || (part.type === "text" && part.text.length === 0)) return;
    const last = segments.at(-1);
    if (!isActivity(part)) segments.push({ kind: "part", index, part });
    else if (last?.kind === "activity") last.parts.push(part);
    else segments.push({ kind: "activity", start: index, parts: [part] });
  });
  return segments;
}

function endsWithText(message: UIMessage): boolean {
  const last = message.parts.at(-1);
  return last?.type === "text" && last.text.length > 0;
}

/** Every citation the message's tool calls returned, de-duplicated, in call order. */
function collectCitations(message: UIMessage): ChatCitation[] {
  const toolParts = message.parts.filter(
    (part): part is ToolPart => isToolPart(part) && part.state === "output-available"
  );
  const hasEvidence = toolParts.some((part) => !LOOKUP_TOOLS.has(toolNameOf(part)) && asCitationList(part.output));
  const seen = new Set<string>();
  const out: ChatCitation[] = [];
  for (const part of toolParts) {
    if (hasEvidence && LOOKUP_TOOLS.has(toolNameOf(part))) continue;
    const list = asCitationList(part.output);
    if (!list) continue;
    for (const citation of list) {
      const key = citationKey(citation);
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(citation);
    }
  }
  return out;
}

/** The message's searches (skipping repeat-guard notes) and how many distinct files it read. */
function collectSearches(message: UIMessage): { searches: SearchRun[]; filesRead: number } {
  const searches: SearchRun[] = [];
  const read = new Set<string>();
  for (const part of message.parts) {
    if (!isToolPart(part) || part.state !== "output-available") continue;
    const output = part.output as Record<string, unknown> | null;
    if (!output || typeof output !== "object") continue;
    const name = toolNameOf(part);
    if (name === "search_text" && output.openAll && output.searched) {
      const searched = output.searched as { query: string | null; mode: string; promotionsAndSpamHidden?: boolean };
      searches.push({
        query: searched.query,
        mode: searched.mode,
        total: Number(output.total ?? 0),
        promotionsAndSpamHidden: !!searched.promotionsAndSpamHidden,
        openAll: output.openAll as SearchRun["openAll"],
      });
    }
    if (name === "read_file" && typeof output.fileId === "string") read.add(output.fileId);
  }
  return { searches, filesRead: read.size };
}

export function ChatMessages({
  messages,
  onRegenerate,
  onOpenCitation,
  showThinking = false,
  running = false,
  onExamplePrompt,
  onAnswerTool,
  judgments,
  onJudge,
}: ChatMessagesProps) {
  if (messages.length === 0 && !showThinking) {
    return (
      <Conversation className="h-full">
        <ConversationContent className="mx-auto w-full max-w-3xl px-4 py-6">
          <div className="flex w-full flex-col gap-6 pt-[18vh]">
            <div className="space-y-1.5">
              <h2 className="text-lg font-medium text-foreground">Ask about your data</h2>
              <p className="text-sm text-muted-foreground">
                The assistant searches the selected datasets and cites every file it uses.
              </p>
            </div>
            {onExamplePrompt && (
              <div className="divide-y divide-border overflow-hidden rounded-lg border border-border">
                {EXAMPLE_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => onExamplePrompt(prompt)}
                    className="group flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left text-sm text-muted-foreground transition-colors hover:bg-muted/40 hover:text-foreground"
                  >
                    {prompt}
                    <ArrowUpRightIcon className="size-3.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
                  </button>
                ))}
              </div>
            )}
          </div>
        </ConversationContent>
      </Conversation>
    );
  }

  return (
    <Conversation className="h-full">
      <ConversationContent className="mx-auto w-full max-w-3xl px-4 py-6">
        {messages.map((message, messageIndex) => {
          const isLast = messageIndex === messages.length - 1;
          const isAssistant = message.role === "assistant";

          const assistantText = isAssistant
            ? message.parts.flatMap((part) => (part.type === "text" ? [part.text] : [])).join("\n\n")
            : "";
          const citations = isAssistant ? collectCitations(message) : [];
          const numberedSources = citations.filter((citation) => citation.kind !== "action");
          const searchSummary = isAssistant ? collectSearches(message) : null;
          const segments = segmentParts(message.parts);

          return (
            <div key={message.id} className="flex w-full">
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                {segments.map((segment, s) => {
                  if (segment.kind === "activity") {
                    return (
                      <AgentActivity
                        key={`${message.id}-a${segment.start}`}
                        parts={segment.parts}
                        live={isLast && running && s === segments.length - 1}
                      />
                    );
                  }
                  const { part, index } = segment;
                  const key = `${message.id}-${index}`;

                  if (part.type === "source-url") {
                    return (
                      <Sources key={key}>
                        <SourcesTrigger count={1} />
                        <SourcesContent>
                          <Source href={part.url}>{part.title ?? part.url}</Source>
                        </SourcesContent>
                      </Sources>
                    );
                  }

                  if (part.type === "text") {
                    return (
                      <Message key={key} from={message.role}>
                        <MessageContent>
                          {isAssistant ? (
                            <CitedAnswer text={part.text} sources={numberedSources} onOpen={onOpenCitation} />
                          ) : (
                            <MessageResponse>{part.text}</MessageResponse>
                          )}
                        </MessageContent>
                      </Message>
                    );
                  }

                  if (isToolPart(part) && toolNameOf(part) === "ask_user") {
                    const output = part.state === "output-available" ? (part.output as AskUserAnswer) : null;
                    return (
                      <AskUserCard
                        key={key}
                        input={part.input as AskUserInput | undefined}
                        answer={output}
                        onAnswer={(answer) => onAnswerTool("ask_user", part.toolCallId, answer)}
                      />
                    );
                  }

                  if (isToolPart(part) && toolNameOf(part) === "plan") {
                    return (
                      <PlanCard
                        key={key}
                        part={part}
                        later={message.parts.slice(index + 1).filter(isToolPart)}
                        live={isLast && running}
                        onAnswer={(answer) => onAnswerTool("plan", part.toolCallId, answer)}
                      />
                    );
                  }

                  if (isToolPart(part) && part.state === "approval-requested") {
                    return (
                      <Confirmation key={key} state={part.state} approval={part.approval}>
                        <ConfirmationRequest>
                          <ConfirmationTitle>{toolNameOf(part)} needs approval</ConfirmationTitle>
                        </ConfirmationRequest>
                      </Confirmation>
                    );
                  }

                  return null;
                })}
                {isLast && running && isAssistant && segments.at(-1)?.kind !== "activity" && !endsWithText(message) && (
                  <AgentActivity parts={[]} live />
                )}

                {isAssistant && assistantText && searchSummary && (
                  <SearchSummary searches={searchSummary.searches} filesRead={searchSummary.filesRead} />
                )}
                {isAssistant && assistantText && (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-1">
                    {isLast && <ChatMessageActions text={assistantText} onRegenerate={onRegenerate} />}
                    {citations.length > 0 && (
                      <Citations
                        citations={citations}
                        onOpen={onOpenCitation}
                        judgments={judgments}
                        onJudge={onJudge}
                      />
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        {showThinking && <AgentActivity parts={[]} live />}
      </ConversationContent>
      <ConversationScrollButton />
    </Conversation>
  );
}
