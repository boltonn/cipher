"use client";

import type { ToolPart } from "@/components/ai-elements/tool";
import AIToolCalls, { type ToolCallItem } from "@/components/kokonutui/ai-tool-calls";
import type { ReasoningUIPart } from "ai";
import { describeToolStep } from "../lib/tool-labels";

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
  };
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
