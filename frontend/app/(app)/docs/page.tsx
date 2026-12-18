import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { SERVICES } from "@/features/docs/lib/analytics";
import { NAV } from "@/lib/nav";
import { cn } from "@/lib/utils";
import { ArrowDown, ArrowRight, Database, Workflow } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

const DOCS_PAGES = NAV.help.find((item) => item.url === "/docs")?.children ?? [];

const PIPELINE = [
  {
    title: "Stage",
    services: ["filetyper", "pyarchive"],
    ml: true,
    description:
      "load-files crawls a folder or S3 prefix and writes one file row per file, pointing where it already is: hashed (MD5 + SHA-256) and typed (filetype_group, filetype, MIME type) by Magika with heuristics on top. Archives (zip, tar, 7z, rar, iso, …) unpack into member files, tried against a passwords file when encrypted. The staged inventory is what every time estimate is sized against.",
  },
  {
    title: "Extract",
    services: ["pyxberg", "pyparse", "pyocr", "pyprompt"],
    ml: true,
    description:
      "Text and structure per filetype group: pyxberg (Kreuzberg) for documents, pyparse for email, contacts and calendars (attachments become child files). Image-based PDF pages and text-bearing images are then read by pyocr: Indra OCR on CPU by default, which keeps where each text block sits, or jina-ocr-v1 on a GPU for poor scans and handwriting. On request, an LLM writes a short summary of any document, email, image, table or code file, searchable like the rest of the text.",
  },
  {
    title: "Embed",
    services: ["clir", "setfitcv"],
    ml: true,
    description:
      "Extracted text is chunked and embedded for multilingual semantic search; images get CLIP embeddings for image-to-image and text-to-image search and for tag classifiers trained from analyst labels. Each enrichment is tracked per file (status, retries), so one failure never blocks the rest.",
  },
  {
    title: "Languages",
    services: ["detect-language", "translate"],
    ml: true,
    description:
      "Every chunk gets a language (fastText on CPU), which drives the search language filter. Non-English text is translated into English by Gemma 4 on pyvllm -- ahead of time with cipher translate, or on request from a search hit or a file. Documents, emails and office files get an English view; translations are cached by passage and can be reviewed and corrected.",
  },
  {
    title: "Images",
    services: ["face", "pyalpr", "pyiddoc"],
    ml: true,
    description:
      "Faces are detected, embedded, matched to known persons and clustered into new ones. License plates on vehicles become license_plate selectors. Passports, ID cards, permits, visas and licences are read (MRZ checks win over what the model reads) into identity documents whose holder, number and portrait resolve to a person.",
  },
  {
    title: "Find mentions",
    services: ["pyselectors", "nerd", "pygliner", "pyprompt", "pytabular"],
    ml: true,
    description:
      "Mentions are pulled from text: selectors (phones, emails, IBANs, …) deterministically; person, organization and location names with a fine-tuned NER model, GLiNER or an LLM; events from .ics files or email bodies; contacts from vCards; each sender's email signature (employer, unit, title, work contact details) by the LLM in any language. Tables are mapped column by column onto the ontology and, once an analyst verifies the mapping, emit mentions and relationships.",
  },
  {
    title: "Resolve",
    services: ["cipher-names", "cipher-places", "pygraph"],
    ml: false,
    description:
      "One call (resolve-entities) runs the whole stage. Every spelling of a name is one name group; each is scored against existing entities (Fellegi-Sunter, explainable per signal): confident matches resolve, uncertain ones wait on the Resolve tab, unmatched ones become auto-created entities to check on the Verify tab. Places resolve against an offline gazetteer. Email headers become directed emailed edges and mailing-list groups; graph-analytics adds communities, PageRank and outlier scores.",
  },
  {
    title: "Store & serve",
    services: ["postgres", "cipher-serve"],
    ml: false,
    description:
      "Postgres is the system of record: records, chunks, vectors (pgvector), BM25 keyword search (pg_search) and geometry (PostGIS), with access enforced per dataset by row-level security. Elasticsearch and Neo4j are optional read models, kept in step by sync-search and sync-graph. The FastAPI backend serves it all, plus a chat agent that searches and cites back into the records.",
  },
  {
    title: "Triage",
    services: ["next.js frontend"],
    ml: false,
    description:
      "Analysts browse datasets and files, search across languages, review entities, faces, events, identity documents, tables and translations, read organization charts, walk the graph, and ask questions in chat. AI/ML-derived surfaces are marked amber so a reviewer always knows what's a model's read versus the data itself.",
  },
].map((stage, i) => ({ ...stage, num: String(i + 1).padStart(2, "0") }));

function SectionEyebrow({ children }: { children: ReactNode }) {
  return <span className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wide">{children}</span>;
}

const FLOW_VARIANTS = {
  default: { border: "border-border bg-foreground/[0.02]", text: "text-foreground" },
  ml: {
    border: "border-annotation/50 bg-annotation/5",
    text: "text-annotation",
  },
  vector: { border: "border-primary/50 bg-primary/5", text: "text-primary" },
  muted: {
    border: "border-muted-foreground/40 bg-transparent",
    text: "text-muted-foreground",
  },
} as const;

function FlowNode({
  title,
  subtitle,
  variant = "default",
  optional = false,
}: {
  title: string;
  subtitle: string;
  variant?: keyof typeof FLOW_VARIANTS;
  /** Dashed border: runs only when chosen (or configured). */
  optional?: boolean;
}) {
  const styles = FLOW_VARIANTS[variant];
  return (
    <div
      className={cn(
        "flex min-w-32 flex-col items-center gap-0.5 rounded-lg border px-3 py-2.5 text-center",
        optional && "border-dashed",
        styles.border
      )}
    >
      <span className={cn("text-xs font-semibold", styles.text)}>{title}</span>
      <span className="font-mono text-[11px] text-muted-foreground">{subtitle}</span>
    </div>
  );
}

/** Every optional analytic, in pipeline order; title = service or `cipher` command. Text analytics need Extract first. */
const OPTIONAL_ANALYTICS: {
  stage: string;
  nodes: {
    title: string;
    subtitle: string;
    variant: keyof typeof FLOW_VARIANTS;
  }[];
}[] = [
  {
    stage: "Extract",
    nodes: [
      { title: "pyxberg · pyparse", subtitle: "text", variant: "ml" },
      { title: "pyocr", subtitle: "OCR", variant: "ml" },
      { title: "summarize", subtitle: "AI summary per file", variant: "ml" },
    ],
  },
  {
    stage: "Embed",
    nodes: [
      { title: "clir", subtitle: "text embeddings", variant: "ml" },
      { title: "setfitcv", subtitle: "image embeddings", variant: "ml" },
    ],
  },
  {
    stage: "Languages",
    nodes: [
      { title: "detect-language", subtitle: "language per chunk", variant: "ml" },
      { title: "translate", subtitle: "into English", variant: "ml" },
    ],
  },
  {
    stage: "Images",
    nodes: [
      {
        title: "extract-locations",
        subtitle: "EXIF GPS → map",
        variant: "default",
      },
      { title: "face", subtitle: "detect faces", variant: "ml" },
      {
        title: "match · cluster faces",
        subtitle: "faces → persons",
        variant: "ml",
      },
      {
        title: "link-face-cooccurrence",
        subtitle: "photo-with edges",
        variant: "default",
      },
      { title: "image heads", subtitle: "tag classifiers", variant: "ml" },
      { title: "pyalpr", subtitle: "license plates", variant: "ml" },
      { title: "pyiddoc", subtitle: "identity documents", variant: "ml" },
    ],
  },
  {
    stage: "Find mentions",
    nodes: [
      {
        title: "pyselectors",
        subtitle: "phones, emails, …",
        variant: "default",
      },
      { title: "gliner · nerd", subtitle: "entity names", variant: "ml" },
      { title: "pyprompt", subtitle: "LLM entities + events", variant: "ml" },
      {
        title: "pyparse .ics",
        subtitle: "calendar events",
        variant: "default",
      },
      { title: "pyparse .vcf", subtitle: "contacts", variant: "default" },
      {
        title: "extract-signatures",
        subtitle: "employer · unit · title",
        variant: "ml",
      },
      { title: "pytabular", subtitle: "table → ontology", variant: "default" },
    ],
  },
  {
    stage: "Resolve",
    nodes: [
      {
        title: "resolve-entities",
        subtitle: "one call: names · duplicates · places · links",
        variant: "default",
      },
      {
        title: "resolve-locations",
        subtitle: "places → gazetteer",
        variant: "default",
      },
      {
        title: "extract-relationships",
        subtitle: "emailed edges",
        variant: "default",
      },
      {
        title: "resolve-event-links",
        subtitle: "events → entities",
        variant: "default",
      },
      { title: "graph-analytics", subtitle: "communities · outliers", variant: "ml" },
    ],
  },
];

export default function DocsPage() {
  return (
    <>
      {/* Masthead */}
      <div className="flex flex-col-reverse items-start gap-8 pb-10 md:flex-row md:items-center md:justify-between">
        <div className="min-w-0">
          <h1 className="text-4xl font-bold tracking-tight text-foreground sm:text-5xl">CIPHER</h1>
          <p className="mt-3 max-w-2xl text-base text-muted-foreground">
            A triage platform for unknown data. Point it at a pile of files, mailboxes, archives, images, tables,
            contacts and calendars, in any language -- it types everything against defined schemas, runs AI/ML
            enrichment over it, resolves who and what is mentioned into entities, and makes the result searchable.
          </p>
          <div className="mt-5 flex flex-wrap gap-x-6 gap-y-2 font-mono text-xs text-muted-foreground">
            <span>
              API <b className="font-semibold text-foreground">FastAPI · cipher-serve</b>
            </span>
            <span>
              UI <b className="font-semibold text-foreground">Next.js</b>
            </span>
            <span>
              STORE <b className="font-semibold text-foreground">PostgreSQL · pgvector · pg_search · PostGIS</b>
            </span>
          </div>
        </div>
        <Image
          src="/cipher-docs-720.webp"
          alt=""
          width={240}
          height={234}
          priority
          className="w-40 shrink-0 rounded-2xl ring-1 ring-primary/20 sm:w-56"
        />
      </div>

      <nav aria-label="Documentation pages" className="grid grid-cols-1 gap-3 pb-10 sm:grid-cols-2 xl:grid-cols-5">
        {DOCS_PAGES.map((page) => (
          <Link
            key={page.url}
            href={page.url}
            className="group flex flex-col gap-1.5 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40"
          >
            <span className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <page.icon className="h-4 w-4 text-primary" />
              {page.title}
              <ArrowRight
                size={14}
                className="ml-auto text-muted-foreground transition-transform group-hover:translate-x-0.5"
              />
            </span>
            <span className="text-sm text-muted-foreground">{page.blurb}</span>
          </Link>
        ))}
      </nav>

      <Separator />

      {/* Pipeline */}
      <section className="py-10">
        <div className="mb-6 flex items-center gap-2.5">
          <Workflow size={16} className="text-primary" />
          <SectionEyebrow>How a file becomes a record</SectionEyebrow>
        </div>
        <div className="flex flex-col">
          {PIPELINE.map((stage, i) => (
            <div
              key={stage.num}
              className={cn(
                "grid grid-cols-[3rem_1fr] gap-5 border-t border-border py-5 pl-3.5 border-l-2",
                i === 0 && "border-t-0",
                stage.ml ? "border-l-annotation/50" : "border-l-transparent"
              )}
            >
              <div className="pt-0.5 font-mono text-xl font-semibold text-foreground/15">{stage.num}</div>
              <div>
                <h3 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-semibold text-foreground">
                  {stage.title}
                  {stage.services.map((s) => (
                    <Badge
                      key={s}
                      variant="outline"
                      asChild={s in SERVICES}
                      className="font-mono text-[11px] font-normal text-muted-foreground"
                    >
                      {s in SERVICES ? (
                        <Link href={`/docs/analytics#${s}`} className="hover:border-primary/40 hover:text-primary">
                          {s}
                        </Link>
                      ) : (
                        s
                      )}
                    </Badge>
                  ))}
                </h3>
                <p className="max-w-2xl text-sm text-muted-foreground">{stage.description}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <Separator />
      {/* Architecture */}
      <section className="py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <Database size={16} className="text-primary" />
          <SectionEyebrow>Architecture</SectionEyebrow>
        </div>
        <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
          Staging always runs; every analytic after it is optional and chosen per dataset, and runs on a CPU or GPU
          worker. Everything lands in one Postgres database. Elasticsearch and Neo4j are optional read models the API
          can read from per repository (DATASTORE__*); writes always go to Postgres.
        </p>

        <Card className="ring-foreground/10">
          <CardContent className="flex flex-col items-center gap-3 py-6">
            <FlowNode title="Raw data" subtitle="unknown files" />
            <ArrowDown size={14} className="text-muted-foreground" />
            <FlowNode title="filetyper · pyarchive" subtitle="stage: type, hash, unpack" variant="ml" />

            <ArrowDown size={14} className="text-muted-foreground" />

            <div className="w-full rounded-xl border border-dashed border-border p-4">
              <p className="mb-3 text-center font-mono text-[11px] text-muted-foreground">
                optional analytics -- chosen per dataset
              </p>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
                {OPTIONAL_ANALYTICS.map((group) => (
                  <div key={group.stage} className="flex flex-col gap-1.5">
                    <span className="text-center text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      {group.stage}
                    </span>
                    {group.nodes.map((node) => (
                      <FlowNode key={node.title} {...node} optional />
                    ))}
                  </div>
                ))}
              </div>
            </div>

            <ArrowDown size={14} className="text-muted-foreground" />

            <div className="flex flex-wrap items-center justify-center gap-2">
              <div className="flex flex-col gap-1.5 rounded-xl border border-border p-2">
                <span className="text-center text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Datastores
                </span>
                <FlowNode title="Postgres" subtitle="pgvector · pg_search · PostGIS" variant="vector" />
                <FlowNode title="Elasticsearch" subtitle="optional read model" variant="muted" optional />
                <FlowNode title="Neo4j" subtitle="optional graph read model" variant="muted" optional />
              </div>
              <ArrowRight size={16} className="shrink-0 text-muted-foreground" />
              <FlowNode title="FastAPI" subtitle="cipher-serve" />
              <ArrowRight size={16} className="shrink-0 text-muted-foreground" />
              <FlowNode title="Next.js frontend" subtitle="search · entities · graph · chat" />
            </div>

            <p className="max-w-md text-center font-mono text-[11px] text-muted-foreground">
              chat answers cite back into indexed records
            </p>
          </CardContent>
        </Card>

        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1.5 font-mono text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-sm bg-annotation" /> AI/ML enrichment
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-sm bg-primary" /> relational + vector
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-3 rounded-sm border border-dashed border-muted-foreground" /> optional
          </span>
        </div>
      </section>
    </>
  );
}
