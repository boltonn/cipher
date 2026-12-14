"use client";

import { Confirmation, ConfirmationRequest, ConfirmationTitle } from "@/components/ai-elements/confirmation";
import { Conversation, ConversationContent, ConversationScrollButton } from "@/components/ai-elements/conversation";
import { Message, MessageContent, MessageResponse } from "@/components/ai-elements/message";
import { Source, Sources, SourcesContent, SourcesTrigger } from "@/components/ai-elements/sources";
import type { ToolPart } from "@/components/ai-elements/tool";
import type { UIMessage, UIMessagePart, UIDataTypes, UITools } from "ai";
import AISuggestions, { type Suggestion } from "@/components/kokonutui/ai-suggestions";
import { ChartColumnIcon, FileTextIcon, PlaneIcon, UsersIcon } from "lucide-react";
import { Fragment } from "react";
import { CipherAvatar } from "@/components/cipher-avatar";
import { type AskChoice, AskUserCard, type AskUserAnswer, type AskUserInput } from "./ask-user-card";
import { asCitationList } from "../lib/tool-output";
import { chartFromToolOutput } from "../lib/tool-chart";
import { AgentActivity, toolNameOf, type ActivityPart } from "./agent-activity";
import { MessageAttachments } from "./message-attachments";
import { ReportChart } from "./report-chart";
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
  /** A starting question under the pointer, for the composer to preview (null when it leaves). */
  onPreviewPrompt?: (text: string | null) => void;
  /** Answer a tool that waits for the analyst (`ask_user`, `plan`); the run resumes with it. */
  onAnswerTool: (tool: "ask_user" | "plan", toolCallId: string, answer: AskUserAnswer | PlanAnswer) => void;
  /** The analyst's judgments on sources, by `citationKey`. */
  judgments: Record<string, Relevance>;
  onJudge: (citation: ChatCitation, relevance: Relevance | null) => void;
}

/** Starting questions, as Kokonut suggestion chips; each icon wears one of the chart colours. */
const EXAMPLE_PROMPTS: Suggestion[] = [
  {
    text: "Summarize what this dataset contains.",
    label: "Summarize this dataset",
    icon: <FileTextIcon />,
    tint: "text-chart-1",
  },
  {
    text: "Who are the people mentioned most often?",
    label: "Who's mentioned most",
    icon: <UsersIcon />,
    tint: "text-chart-2",
  },
  {
    text: "Find messages about travel or meetings.",
    label: "Travel or meetings",
    icon: <PlaneIcon />,
    tint: "text-chart-3",
  },
  {
    text: "Chart the emails per month for a report.",
    label: "Chart emails per month",
    icon: <ChartColumnIcon />,
    tint: "text-chart-4",
  },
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

/** Each prepared choice's page, from the tool results that offered it (the model may drop links when it asks). */
function choiceLinks(message: UIMessage): Map<string, string> {
  const links = new Map<string, string>();
  for (const part of message.parts) {
    if (!isToolPart(part) || part.state !== "output-available") continue;
    const choices = (part.output as { choices?: AskChoice[] } | null)?.choices;
    for (const choice of Array.isArray(choices) ? choices : []) {
      if (choice.id && choice.href) links.set(choice.id, choice.href);
    }
  }
  return links;
}

/** An `ask_user` question with every choice linked to its page. */
function withLinks(input: AskUserInput | undefined, links: Map<string, string>): AskUserInput | undefined {
  if (!input?.options) return input;
  return {
    ...input,
    options: input.options.map((option) =>
      typeof option === "string" || option.href || !option.id ? option : { ...option, href: links.get(option.id) }
    ),
  };
}

/** The entries the analyst picked in an `ask_user` card: the answer is about them, so they're sources. */
function pickedCitations(part: ToolPart, links: Map<string, string>): ChatCitation[] | null {
  const ids = new Set((part.output as AskUserAnswer | undefined)?.ids ?? []);
  const options = withLinks(part.input as AskUserInput | undefined, links)?.options ?? [];
  const picked = options.flatMap((option) =>
    typeof option !== "string" && option.id && option.href && ids.has(option.id)
      ? [
          {
            kind: "entity" as const,
            displayName: option.label,
            snippet: option.detail ?? "",
            score: 1,
            href: option.href,
          },
        ]
      : []
  );
  return picked.length ? picked : null;
}

/** Every citation the message's tool calls returned, de-duplicated, in call order. */
function collectCitations(message: UIMessage): ChatCitation[] {
  const toolParts = message.parts.filter(
    (part): part is ToolPart => isToolPart(part) && part.state === "output-available"
  );
  const hasEvidence = toolParts.some((part) => !LOOKUP_TOOLS.has(toolNameOf(part)) && asCitationList(part.output));
  const links = choiceLinks(message);
  const seen = new Set<string>();
  const out: ChatCitation[] = [];
  for (const part of toolParts) {
    if (hasEvidence && LOOKUP_TOOLS.has(toolNameOf(part))) continue;
    const list = toolNameOf(part) === "ask_user" ? pickedCitations(part, links) : asCitationList(part.output);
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
  onPreviewPrompt,
  onAnswerTool,
  judgments,
  onJudge,
}: ChatMessagesProps) {
  if (messages.length === 0 && !showThinking) {
    return (
      <Conversation className="h-full">
        <ConversationContent className="mx-auto w-full max-w-3xl px-4 py-6">
          <div className="flex w-full flex-col gap-6 pt-[18vh]">
            <div className="flex items-center gap-4">
              <CipherAvatar size="lg" />
              <div className="space-y-1.5">
                <h2 className="text-lg font-medium text-foreground">Ask about your data</h2>
                <p className="text-sm text-muted-foreground">
                  The assistant searches the selected datasets and cites every file it uses.
                </p>
              </div>
            </div>
            {onExamplePrompt && (
              <AISuggestions
                composer={false}
                greeting=""
                className="min-h-0 max-w-none"
                suggestions={EXAMPLE_PROMPTS}
                onSend={onExamplePrompt}
                onHover={(suggestion) => onPreviewPrompt?.(suggestion?.text ?? null)}
              />
            )}
          </div>
        </ConversationContent>
      </Conversation>
    );
  }

  const lastUserIndex = messages.findLastIndex((message) => message.role === "user");
  const replyStarted = messages
    .slice(lastUserIndex + 1)
    .some((message) => message.parts.some((part) => part.type === "text" || isToolPart(part)));
  // Numbered from 1 in the order sent, as the agent numbers them: what [attachment N, page P] points at.
  const attachments = messages.flatMap((message) =>
    message.role === "user" ? message.parts.filter((part) => part.type === "file") : []
  );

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
                {isAssistant && (
                  <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                    <CipherAvatar size="sm" live={isLast && running} />
                    CIPHER
                  </div>
                )}
                {segments.map((segment, s) => {
                  if (segment.kind === "activity") {
                    return (
                      <Fragment key={`${message.id}-a${segment.start}`}>
                        <AgentActivity parts={segment.parts} live={isLast && running && s === segments.length - 1} />
                        {segment.parts.map((part, p) => {
                          const chart = "output" in part ? chartFromToolOutput(part.output) : null;
                          return chart && <ReportChart key={`${message.id}-c${segment.start}-${p}`} {...chart} />;
                        })}
                      </Fragment>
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

                  if (part.type === "file") {
                    const files = message.parts.filter((p) => p.type === "file");
                    // All of a message's files show together, at the first one.
                    if (files[0] !== part) return null;
                    return (
                      <MessageAttachments
                        key={key}
                        files={files}
                        isReading={running && messageIndex === lastUserIndex && !replyStarted}
                      />
                    );
                  }

                  // Claude summarized the earlier conversation server-side to stay inside its window.
                  if (part.type === "data-compaction") {
                    return (
                      <p key={key} className="text-muted-foreground text-xs">
                        Earlier conversation summarized to make room. The assistant works from the summary.
                      </p>
                    );
                  }

                  if (part.type === "text") {
                    return (
                      <Message key={key} from={message.role}>
                        <MessageContent>
                          {isAssistant ? (
                            <CitedAnswer
                              text={part.text}
                              sources={numberedSources}
                              attachments={attachments}
                              onOpen={onOpenCitation}
                            />
                          ) : (
                            <MessageResponse>{part.text}</MessageResponse>
                          )}
                        </MessageContent>
                      </Message>
                    );
                  }

                  if (isToolPart(part) && toolNameOf(part) === "ask_user") {
                    const output = part.state === "output-available" ? (part.output as AskUserAnswer) : null;
                    // A second question in the same step is skipped by the backend: the analyst sees the first.
                    if (output && (output as { skipped?: boolean }).skipped) return null;
                    return (
                      <AskUserCard
                        key={key}
                        input={withLinks(part.input as AskUserInput | undefined, choiceLinks(message))}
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
        {showThinking && (
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <CipherAvatar size="sm" live />
              CIPHER
            </div>
            <AgentActivity parts={[]} live />
          </div>
        )}
      </ConversationContent>
      <ConversationScrollButton />
    </Conversation>
  );
}
