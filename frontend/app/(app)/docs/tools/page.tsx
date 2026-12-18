import { DocsIntro } from "@/features/docs/components/docs-intro";
import { SectionTitle } from "@/features/docs/components/section-title";
import { ArrowRight, BookOpen, Compass, MessageSquare, Search, type LucideIcon } from "lucide-react";
import Link from "next/link";

/** The chat assistant's tools (`api/agent/tools.py`), in plain words; `when` = only offered then. */
const CHAT_TOOLS: { name: string; tool: string; does: string; when?: string }[] = [
  {
    name: "Describe the data",
    tool: "describe_data",
    does: "Orients itself: which datasets and kinds of files there are, content dates, top people, mail flows, places and identifiers, and what isn't searchable yet (no text, OCR pending, archives not unpacked).",
  },
  {
    name: "Plan searches",
    tool: "plan",
    does: "Before a question that needs several searches, shows you the 2-5 it means to run so you can approve, edit or drop them.",
    when: "Guided mode",
  },
  {
    name: "Search text",
    tool: "search_text",
    does: "What documents and emails say: keyword, semantic or hybrid, filtered by people, who wrote to whom, dates and tags. Promotions and spam are left out unless asked for. Comes with Open all in search.",
  },
  {
    name: "Search files",
    tool: "search_files",
    does: "Files by name, folder, file type, extension or file date, and a folder's subfolders with counts.",
  },
  {
    name: "Search entities",
    tool: "search_entity",
    does: "People, organizations, places and identifiers (emails, phone numbers, …) by name or value, including names not yet resolved. When a name fits several people, it asks you which one.",
  },
  {
    name: "Search the graph",
    tool: "search_graph",
    does: "From one or more entities: their strongest connections, who emailed whom in a period, or links such as membership of an organization or taking part in an event.",
  },
  {
    name: "Search events",
    tool: "search_events",
    does: "Events by date, participant, type or title.",
    when: "the datasets have events",
  },
  {
    name: "Search images",
    tool: "search_images",
    does: "Images matching a description, or pictures that look like an attached one (same scene, document or copy).",
    when: "the datasets have images",
  },
  {
    name: "Search faces",
    tool: "search_faces",
    does: "Finds the people in an attached photo, each face searched on its own.",
    when: "an image is attached",
  },
  {
    name: "Timeline",
    tool: "timeline",
    does: "Counts emails or events per day, month or year, by person, direction or type -- the numbers behind its charts.",
    when: "the datasets have email or events",
  },
  {
    name: "Read a file",
    tool: "read_file",
    does: "A file's text, whole or a passage, to quote and cite.",
  },
  {
    name: "Read an attachment",
    tool: "read_attachment",
    does: "Reads on through a long file you attached to the message.",
    when: "a file is attached",
  },
  {
    name: "Read an entity",
    tool: "read_entity",
    does: "An entity's profile: names, identifiers, details and its top mentions.",
  },
  {
    name: "Propose",
    tool: "propose",
    does: "Files a merge of two entities, or an address link, as a suggestion for you to accept or reject. Changes nothing itself.",
  },
  {
    name: "Ask you",
    tool: "ask_user",
    does: "Asks a question in the chat -- which person you mean, how to narrow a large result -- with choices to click.",
  },
];

type ChatTool = (typeof CHAT_TOOLS)[number];

const TOOLS: Record<string, ChatTool> = Object.fromEntries(CHAT_TOOLS.map((tool) => [tool.tool, tool]));

/** The tools by what the assistant uses them for; every tool in CHAT_TOOLS appears once. */
const TOOL_GROUPS: { id: string; title: string; icon: LucideIcon; description: string; tools: string[] }[] = [
  {
    id: "oriented",
    title: "Get oriented",
    icon: Compass,
    description: "What is in the data, and which searches to run.",
    tools: ["describe_data", "plan"],
  },
  {
    id: "search",
    title: "Search",
    icon: Search,
    description: "Find the records that answer the question.",
    tools: [
      "search_text",
      "search_files",
      "search_entity",
      "search_graph",
      "search_events",
      "search_images",
      "search_faces",
      "timeline",
    ],
  },
  {
    id: "read",
    title: "Read",
    icon: BookOpen,
    description: "Open what a search found.",
    tools: ["read_file", "read_attachment", "read_entity"],
  },
  {
    id: "suggest",
    title: "Suggest and ask",
    icon: MessageSquare,
    description: "Hand a change or a question back to you; nothing changes without your say.",
    tools: ["propose", "ask_user"],
  },
];

function ToolRow({ name, tool, does, when }: ChatTool) {
  return (
    <div className="flex flex-col gap-1 px-3.5 py-2.5 sm:flex-row sm:gap-4">
      <dt className="sm:w-48 sm:shrink-0">
        <span className="block text-sm font-medium text-foreground">{name}</span>
        <code className="text-xs text-muted-foreground">{tool}</code>
      </dt>
      <dd className="text-sm text-muted-foreground">
        {does}
        {when && <span className="mt-1 block text-xs">Only when {when}.</span>}
      </dd>
    </div>
  );
}

export default function DocsToolsPage() {
  return (
    <>
      <DocsIntro title="Agentic tools">
        <p>
          What the chat assistant can do. It picks its own steps from these, only ever over the datasets you selected
          and can open, and every answer shows the steps it took and cites its sources. A tool marked <i>only when</i>{" "}
          is offered only then.
        </p>
      </DocsIntro>
      <div className="flex max-w-3xl flex-col gap-8">
        {TOOL_GROUPS.map((group) => (
          <section key={group.id}>
            <SectionTitle id={group.id} icon={group.icon} title={group.title} info={group.description} />
            <dl className="divide-y divide-border/60 rounded-lg border border-border">
              {group.tools.map((tool) => (
                <ToolRow key={tool} {...TOOLS[tool]} />
              ))}
            </dl>
          </section>
        ))}
      </div>
      <Link href="/chat" className="mt-3 inline-flex items-center gap-1 text-sm text-primary hover:underline">
        Open chat <ArrowRight size={13} />
      </Link>
    </>
  );
}
