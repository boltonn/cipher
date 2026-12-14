"use client";

import type { ToolPart } from "@/components/ai-elements/tool";
import AIToolCalls, { type ToolCallItem } from "@/components/kokonutui/ai-tool-calls";
import type { ReasoningUIPart } from "ai";
import { ExternalLink } from "lucide-react";
import { describeToolStep } from "../lib/tool-labels";
import { asCitationList } from "../lib/tool-output";
import type { ChatCitation } from "../types";

/** One step of the agent's work: a tool call or a stretch of reasoning. */
export type ActivityPart = ToolPart | ReasoningUIPart;

export function toolNameOf(part: ToolPart): string {
  return part.type === "dynamic-tool" ? part.toolName : part.type.replace(/^tool-/, "");
}

function isTool(part: ActivityPart): part is ToolPart {
  return part.type !== "reasoning";
}

const ENDED = new Set<string>(["output-available", "output-error", "output-denied"]);

function asCall(part: ToolPart): ToolCallItem {
  const name = toolNameOf(part);
  const ended = ENDED.has(part.state);
  const running = describeToolStep(name, part.input);
  const done = describeToolStep(name, part.input, ended ? part.output : undefined, true);
  return {
    id: part.toolCallId,
    tool: name,
    running: running.label,
    done: done.label,
    detail: done.detail,
    result: done.result,
    state: part.state,
    error: part.state === "output-error" ? "Failed" : undefined,
    preview: part.state === "output-available" ? <Found citations={asCitationList(part.output)} /> : undefined,
  };
}

const PREVIEW_ROWS = 8;

function linkFor(citation: ChatCitation): string | undefined {
  if (citation.href) return citation.href;
  return citation.fileId ? `/files/${citation.fileId}` : undefined;
}

/** What one tool call found: its records, each opening in a new tab. */
function Found({ citations }: { citations: ChatCitation[] | null }) {
  if (!citations?.length) return <p className="py-1 text-xs text-muted-foreground">Nothing found.</p>;
  return (
    <ul className="space-y-0.5 py-1">
      {citations.slice(0, PREVIEW_ROWS).map((citation, index) => {
        const href = linkFor(citation);
        const text = (
          <>
            <span className="truncate text-foreground">{citation.displayName}</span>
            {citation.snippet && (
              <span className="min-w-0 flex-1 truncate text-muted-foreground">{citation.snippet}</span>
            )}
          </>
        );
        return (
          <li key={`${citation.displayName}-${index}`} className="text-xs">
            {href ? (
              <a
                href={href}
                target="_blank"
                rel="noreferrer"
                className="group flex items-center gap-2 rounded px-1 py-0.5 hover:bg-muted"
              >
                {text}
                <ExternalLink className="size-3 shrink-0 text-muted-foreground opacity-0 group-hover:opacity-100" />
              </a>
            ) : (
              <span className="flex items-center gap-2 px-1 py-0.5">{text}</span>
            )}
          </li>
        );
      })}
      {citations.length > PREVIEW_ROWS && (
        <li className="px-1 text-xs text-muted-foreground">and {citations.length - PREVIEW_ROWS} more</li>
      )}
    </ul>
  );
}

/** Shown while the model thinks between tool calls, so the list keeps a live row. */
const THINKING: ToolCallItem = { id: "thinking", tool: "thinking", running: "Thinking", state: "input-available" };

interface AgentActivityProps {
  parts: ActivityPart[];
  /** The agent is still working on this stretch (the reply hasn't moved past it). */
  live: boolean;
}

/**
 * The agent's tool calls between two pieces of its reply, as Kokonut's AI Tool Calls: rows with a
 * live timer while it works, folded to "Used N tools" once it moves on. Reasoning isn't listed.
 */
export function AgentActivity({ parts, live }: AgentActivityProps) {
  const calls = parts.filter(isTool).map(asCall);
  const working = calls.some((call) => !ENDED.has(call.state ?? ""));
  const shown = live && !working ? [...calls, THINKING] : calls;
  if (shown.length === 0) return null;
  return <AIToolCalls calls={shown} className="max-w-none" />;
}
