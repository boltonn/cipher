import { humanize } from "@/lib/utils";

/** Human-readable labels for agent tool calls, shown in the chat's tool header. */

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A non-empty string arg; bare UUIDs read as "entity" -- the sources carry the names. */
function str(value: unknown): string | undefined {
  if (typeof value !== "string" || value.length === 0) return undefined;
  return UUID.test(value) ? "entity" : value;
}

/** How each entity filter reads in a label: "about X", "from X", "to X", "between X and Y". */
const ENTITY_FILTERS = [
  ["entity_ids", "about"],
  ["sent_from", "from"],
  ["sent_to", "to"],
  ["participants", "between"],
] as const;

/** "Greg Wexley" / "entity +2": one identity plus however many extra ids were passed with it. */
function describeIds(value: unknown): string | undefined {
  const ids = (Array.isArray(value) ? value : [value]).map(str).filter(Boolean);
  if (ids.length === 0) return undefined;
  return ids.length === 1 ? ids[0] : `${ids[0]} +${ids.length - 1}`;
}

/** `from entity · to entity +1 · 2020-01-01 → 2020-12-31` for whichever filters a call set. */
function describeFilters(input: Record<string, unknown>): string | undefined {
  const parts = ENTITY_FILTERS.flatMap(([key, word]) => {
    const shown = describeIds(input[key]);
    return shown ? [`${word} ${shown}`] : [];
  });
  const names = describeIds(input.names);
  if (names) parts.push(`named ${names}`);
  const from = str(input.date_from);
  const to = str(input.date_to);
  if (from || to) parts.push(`${from ?? "…"} → ${to ?? "…"}`);
  return parts.length ? parts.join(" · ") : undefined;
}

function describeHops(value: unknown): string | undefined {
  return typeof value === "number" && value > 0 ? `+${value} hop${value > 1 ? "s" : ""}` : undefined;
}

/** What each step says while it runs, and once it's done. */
const TOOL_LABELS: Record<string, { running: string; done: string }> = {
  describe_data: { running: "Describing the data", done: "Described the data" },
  search_text: { running: "Searching text", done: "Searched text" },
  search_files: { running: "Searching files", done: "Searched files" },
  search_entity: { running: "Looking up", done: "Looked up" },
  search_graph: { running: "Searching connections", done: "Searched connections" },
  search_events: { running: "Searching events", done: "Searched events" },
  search_images: { running: "Searching images", done: "Searched images" },
  read_file: { running: "Reading a file", done: "Read a file" },
  read_entity: { running: "Opening an entity", done: "Opened an entity" },
  timeline: { running: "Counting over time", done: "Counted over time" },
  propose: { running: "Proposing a change", done: "Proposed a change for your review" },
};

/** What `search_text` actually ranked by -- the tool reports it, since it may differ from the args. */
function searched(output: unknown): Record<string, unknown> | undefined {
  return isRecord(output) && isRecord(output.searched) ? output.searched : undefined;
}

function describeSearch(input: Record<string, unknown>, output: unknown): string | undefined {
  const ran = searched(output);
  const query = str(ran ? ran.query : input.query);
  const newest = humanize(String(ran?.sortBy ?? input.sort_by ?? "")) === "date created";
  return (
    [
      query && `"${query}"`,
      query && str(ran?.mode ?? input.mode ?? "hybrid"),
      newest && "newest first",
      describeFilters(input),
      describeHops(input.connected_hops),
      str(input.filetype_group),
    ]
      .filter(Boolean)
      .join(" · ") || undefined
  );
}

const TOOL_DETAILS: Record<string, (input: Record<string, unknown>, output: unknown) => string | undefined> = {
  search_text: describeSearch,
  search_entity: (input) => str(input.name) ?? str(input.selector_value),
  search_graph: (input) =>
    [str(input.relationship_type), str(input.direction), describeFilters(input)].filter(Boolean).join(" · ") ||
    undefined,
  search_files: (input) =>
    [
      str(input.name),
      str(input.folder),
      str(input.filetype_group),
      describeIds(input.extensions),
      describeFilters(input),
    ]
      .filter(Boolean)
      .join(" · ") || undefined,
  search_events: (input) =>
    [str(input.query), str(input.event_type), describeIds(input.names), describeFilters(input)]
      .filter(Boolean)
      .join(" · ") || undefined,
  search_images: (input) => [str(input.query), describeFilters(input)].filter(Boolean).join(" · ") || undefined,
  read_entity: (input) => str(input.entity_id),
  timeline: (input) =>
    [str(input.of) ?? "emails", `by ${str(input.period) ?? "month"}`, describeIds(input.people), describeFilters(input)]
      .filter(Boolean)
      .join(" · "),
  propose: (input) => (input.change === "merge" ? "merge" : "address links"),
};

export interface ToolStep {
  label: string;
  detail?: string;
  /** A short result once it's done, e.g. "221 matches". */
  result?: string;
}

function plural(count: number, noun: string): string {
  const many = /(s|x|ch|sh)$/.test(noun) ? `${noun}es` : `${noun}s`;
  return `${count.toLocaleString()} ${count === 1 ? noun : many}`;
}

/** The result in a few words, from the counts every tool returns. */
function describeResult(toolName: string, output: unknown): string | undefined {
  if (!isRecord(output)) return undefined;
  if (Array.isArray(output.choices)) return plural(output.choices.length, "match");
  if (Array.isArray(output.sameEntityIds)) return "1 person, several entries";
  if (typeof output.total === "number") return plural(output.total, toolName === "timeline" ? "item" : "match");
  if (Array.isArray(output.citations)) return plural(output.citations.length, "result");
  if (Array.isArray(output.nodes)) return plural(output.nodes.length, "connection");
  if (Array.isArray(output.folders)) return plural(output.folders.length, "folder");
  return undefined;
}

/** A tool call as one step: what it does, its main arguments, and (when done) its result. */
export function describeToolStep(toolName: string, input: unknown, output?: unknown, done = false): ToolStep {
  const labels = TOOL_LABELS[toolName];
  const fallback = toolName.replace(/_/g, " ");
  return {
    label: (done ? labels?.done : labels?.running) ?? fallback,
    detail: isRecord(input) ? TOOL_DETAILS[toolName]?.(input, output) : undefined,
    result: done ? describeResult(toolName, output) : undefined,
  };
}
