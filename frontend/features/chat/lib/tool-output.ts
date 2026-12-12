import { summarizeToolPayload } from "./summarize-tool-payload";
import type { ChatCitation } from "../types";

/** A tool output is a citation list if it's a non-empty array of citation-shaped objects,
 * or an object carrying one under `citations` (e.g. `search_graph` totals + people). */
export function asCitationList(output: unknown): ChatCitation[] | null {
  if (typeof output === "object" && output !== null && "citations" in output) {
    return asCitationList(output.citations);
  }
  if (!Array.isArray(output) || output.length === 0) return null;
  const first = output[0];
  if (typeof first !== "object" || first === null) return null;
  if (!("displayName" in first) || !("kind" in first)) return null;
  return output as ChatCitation[];
}

/** A tool's output for its trace card. Citation lists (already shown as the message's
 * Sources) collapse to a count + names instead of their full JSON. */
export function summarizeToolOutput(output: unknown): unknown {
  const citations = asCitationList(output);
  if (!citations) return summarizeToolPayload(output);
  const sources = citations.map((c) => c.displayName);
  if (Array.isArray(output)) return { results: citations.length, sources };
  const rest = Object.fromEntries(
    Object.entries(output as Record<string, unknown>).filter(([key]) => key !== "citations")
  );
  return { ...(summarizeToolPayload(rest) as object), results: citations.length, sources };
}
