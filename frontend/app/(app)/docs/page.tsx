"use client";

import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";
import {
  ArrowDown,
  Archive,
  ArrowRight,
  Box,
  Braces,
  CalendarDays,
  Code2,
  Database,
  FileText,
  HelpCircle,
  IdCard,
  ImageIcon,
  Mail,
  Share2,
  Table2,
  Workflow,
} from "lucide-react";
import { SchemaBrowser } from "@/features/docs/components/schema-browser";
import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

type ServiceLinks = { model?: string; code?: string };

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
    services: ["pyxberg", "pyparse", "pyocr"],
    ml: true,
    description:
      "Text and structure per filetype group: pyxberg (Kreuzberg) for documents, pyparse for email, contacts and calendars (attachments become child files). Image-based PDF pages and text-bearing images are then read by pyocr: Indra OCR on CPU by default, which keeps where each text block sits, or jina-ocr-v1 on a GPU for poor scans and handwriting.",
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

const FILETYPES: {
  name: string;
  icon: ReactNode;
  description: string;
  extensions: string[];
  handler: string;
}[] = [
  {
    name: "Documents",
    icon: <FileText size={16} />,
    description:
      "Office files, PDFs, and plain text -- extracted, OCR'd where pages are scanned, chunked, and embedded for keyword and semantic search.",
    extensions: [".pdf", ".docx", ".pptx", ".txt", ".rtf", ".html", ".doc"],
    handler: "pyxberg · pyocr → clir",
  },
  {
    name: "Emails",
    icon: <Mail size={16} />,
    description:
      "Headers, participants, body, and attachments (split back out as child files). Headers feed selectors and directed emailed edges between addresses; the sender's email signature feeds who they work for, in which unit, and their work phone / address.",
    extensions: [".eml", ".msg"],
    handler: "pyparse → clir",
  },
  {
    name: "Contacts",
    icon: <IdCard size={16} />,
    description:
      "vCards parsed into contact records, then into name and selector mentions (with member_of for organizations) for entity resolution.",
    extensions: [".vcf"],
    handler: "pyparse → mentions",
  },
  {
    name: "Calendars",
    icon: <CalendarDays size={16} />,
    description:
      "Calendar entries become events with participants and places, linked to entities and locations once resolved.",
    extensions: [".ics"],
    handler: "pyparse → events",
  },
  {
    name: "Images",
    icon: <ImageIcon size={16} />,
    description:
      "Embedded for image-to-image and text-to-image search, scanned for faces (matched or clustered into persons), license plates and identity documents, OCR'd when they carry text, and mapped from EXIF GPS.",
    extensions: [".jpg", ".png", ".gif", ".tiff", ".webp", ".heic"],
    handler: "setfitcv · face · pyalpr · pyiddoc",
  },
  {
    name: "Tables",
    icon: <Table2 size={16} />,
    description:
      "Spreadsheets and delimited files are profiled without loading them whole; each column is typed onto the ontology (names, dates of birth, phones, amounts, …) and, once an analyst verifies the mapping, rows become mentions and relationships.",
    extensions: [".csv", ".tsv", ".xlsx", ".xls", ".ods", ".parquet", ".jsonl"],
    handler: "pytabular → map-tables / emit-tables",
  },
  {
    name: "Archives",
    icon: <Archive size={16} />,
    description:
      "Unpacked into member files (nested archives pass by pass), each staged like any other file with the archive as its parent; encrypted members are tried with each password in the passwords file. Compressed single files decode in place.",
    extensions: [".zip", ".tar.gz", ".7z", ".rar", ".iso", ".gz"],
    handler: "pyarchive (sandboxed 7-Zip)",
  },
  {
    name: "Unclassified",
    icon: <HelpCircle size={16} />,
    description:
      "Anything Magika and the heuristics can't confidently bucket still gets hashed, sized, and made browsable -- nothing silently drops out of the dataset.",
    extensions: ["other / binary"],
    handler: "filetyper (fallback)",
  },
];

const ANALYTICS: {
  name: string;
  role: "AI/ML" | "Parser";
  description: string;
  tech: string;
  /** `cipher` CLI commands that run it -- see docs/running-analytics.md. */
  commands: string[];
  links: ServiceLinks;
  /** Interchangeable engines and when to pick each (rendered as "When to use which"). */
  engines?: {
    name: string;
    runs: string;
    useFor: string;
    weakerOn: string;
  }[];
}[] = [
  {
    name: "filetyper",
    role: "AI/ML",
    description:
      "Types every file by combining filetype heuristics with Google's Magika where heuristics lack specificity -- the first stop for every ingested file.",
    tech: "Magika (AI-based file identification)",
    commands: ["load-files"],
    links: { model: "#", code: "#" },
  },
  {
    name: "pyxberg",
    role: "AI/ML",
    description:
      "Rust-based document text extraction. Records which PDF pages are image-based so the OCR step reads just those; inline EasyOCR / Tesseract is only an offline fallback (--ocr-backend) when no GPU is available.",
    tech: "Kreuzberg (+ optional EasyOCR / Tesseract)",
    commands: ["extract-text"],
    links: { model: "#", code: "#" },
  },
  {
    name: "pyparse",
    role: "Parser",
    description: "Structured parsing for email, contacts, calendars, and legacy Microsoft Office formats.",
    tech: ".eml · .msg · .vcf · .ics · legacy .doc/.ppt",
    commands: ["extract-text", "extract-contact-entities", "extract-events"],
    links: { code: "#" },
  },
  {
    name: "pyocr",
    role: "AI/ML",
    description:
      "Reads image-based PDF pages and text-bearing images into the file's extracted text, page by page, tables included. Two engines behind one step: Indra OCR by default, or jina-ocr-v1 with --engine jina (Engine on the request form). Indra keeps where each text block sits, so the viewer can draw it over the page and OCR text can be corrected in place. Files already OCR'd aren't re-read by a later run with the other engine.",
    tech: "Indra OCR (ONNX, in-process) · jina-ocr-v1 (via pyvllm)",
    commands: ["ocr", "ocr --engine jina"],
    links: { model: "#", code: "#" },
    engines: [
      {
        name: "Indra OCR (default)",
        runs: "CPU · inside the step, no server, no GPU · OpenRAIL-M weights (free under $20M revenue)",
        useFor:
          "Clean printed scans and screenshots in bulk, CPU-only hosts, quick top-up runs. Latin, Cyrillic, Greek, CJK, Arabic / Persian / Hebrew, Indic scripts, Thai and more.",
        weakerOn:
          "Handwriting, degraded scans, merged-cell or unruled tables, charts (read as cell grids). No figure captions.",
      },
      {
        name: "jina-ocr-v1",
        runs: "GPU · local vLLM server, started and stopped by the step · CC BY-NC weights",
        useFor:
          "Poor or noisy scans, phone photos of paper, handwriting, forms, complex or borderless tables. Can caption figures.",
        weakerOn: "Speed when no GPU is free; now and then loops on a page (cut back and counted as cut short).",
      },
    ],
  },
  {
    name: "pyvllm",
    role: "AI/ML",
    description:
      "Every local model on one vLLM install, each its own server on localhost: the LLM behind chat, pyprompt and identity-document reading; a second copy for translation; and jina-ocr-v1 for pyocr's jina engine. Steps that need a model start and stop it.",
    tech: "vLLM · Gemma 4 E4B · jina-ocr-v1",
    commands: ["translate", "extract-llm", "ocr --engine jina"],
    links: { model: "#", code: "#" },
  },
  {
    name: "language ID",
    role: "AI/ML",
    description:
      "The language of every text chunk, on CPU: what the search language filter uses and what translate sends. Junk text (codes, tables of numbers) is rarely mistaken for a foreign language.",
    tech: "fastText lid.176 (lingua with --detector lingua)",
    commands: ["detect-language"],
    links: { model: "#", code: "#" },
  },
  {
    name: "translation",
    role: "AI/ML",
    description:
      "Non-English text into English: ahead of time for a whole dataset, or on request from a search hit or an open file. Cached by passage, so repeats cost nothing. Documents, emails, PDFs and office files get an English view (right-to-left scans go through OCR first); translations can be reviewed and corrected.",
    tech: "Gemma 4 E4B on pyvllm · pyprompt translate pack",
    commands: ["translate"],
    links: { code: "#" },
  },
  {
    name: "clir",
    role: "AI/ML",
    description:
      "Multilingual text embedding for document and email chunks -- the semantic half of hybrid search, across languages.",
    tech: "Jina multilingual embeddings",
    commands: ["embed-text"],
    links: { model: "#", code: "#" },
  },
  {
    name: "setfitcv",
    role: "AI/ML",
    description:
      "CLIP image embedding -- powers image-to-image and text-to-image search, reads EXIF GPS into locations, and filters which images are worth OCR. Tag heads: train one small classifier per analyst tag on the stored embeddings, then score every image with it.",
    tech: "CLIP (image/text joint embedding)",
    commands: ["embed-images", "extract-locations", "train-image-heads", "score-image-heads"],
    links: { model: "#", code: "#" },
  },
  {
    name: "face",
    role: "AI/ML",
    description:
      "Face detection and embedding across every image, then matching to known persons and clustering the rest into new ones. Faces marked “not a face” auto-reject their look-alikes; people sharing a photo get appears_in_photo_with edges.",
    tech: "InsightFace",
    commands: ["detect-faces", "match-faces", "cluster-faces", "reject-similar-faces", "link-face-cooccurrence"],
    links: { model: "#", code: "#" },
  },
  {
    name: "pyalpr",
    role: "AI/ML",
    description:
      "License plates on vehicles in photos. A vehicle detector gates out signs and screenshots first; confident reads become license_plate selectors, the rest stay as suggestions.",
    tech: "YOLO vehicle + plate detection · plate OCR",
    commands: ["detect-plates"],
    links: { model: "#", code: "#" },
  },
  {
    name: "pyiddoc",
    role: "AI/ML",
    description:
      "Passports, ID cards, residence permits, visas and driving licences in images and PDFs. Candidates are found by MRZ, document words or CLIP score; the machine-readable zone is parsed and its check digits verified, and the local LLM reads the printed fields -- checked MRZ values win. Each document becomes a structured record that resolve-entities matches to a person.",
    tech: "MRZ parser + check digits (no model) · Indra OCR · Gemma 4",
    commands: ["read-identity-documents"],
    links: { code: "#" },
  },
  {
    name: "pyarchive",
    role: "Parser",
    description:
      "Safe, streaming archive extraction: zip and tar in-process, everything else by 7-Zip in a sandbox. Nested archives unpack pass by pass; duplicates, zip bombs and self-containing archives are skipped; encrypted members are tried with each password in the passwords file.",
    tech: "Python stdlib · sandboxed 7-Zip",
    commands: ["extract-archives"],
    links: { code: "#" },
  },
  {
    name: "pytabular",
    role: "Parser",
    description:
      "Profiles messy spreadsheets and delimited files without loading them whole, types each column onto the ontology (names, dates of birth, addresses, phones, amounts, …) and proposes entities per row and the relationships between them. Analysts verify the mapping on the Tables page before anything is written.",
    tech: "Column profiling + typing, no LLM",
    commands: ["map-tables", "emit-tables"],
    links: { code: "#" },
  },
  {
    name: "pyselectors",
    role: "Parser",
    description:
      "Deterministic extraction of strong identifiers -- phone, email, IBAN, passport, IMEI, crypto address, … -- normalized, validated, and context-scored. About 1 ms per document.",
    tech: "Pattern packs, no ML",
    commands: ["extract-selectors"],
    links: { code: "#" },
  },
  {
    name: "pygliner",
    role: "AI/ML",
    description:
      "Zero-shot, multilingual entity and relation extraction; labels come from the ontology at inference time.",
    tech: "GLiNER2.5",
    commands: ["extract-entities --extractor gliner"],
    links: { model: "#", code: "#" },
  },
  {
    name: "nerd",
    role: "AI/ML",
    description:
      "Supervised multilingual named-entity recognition -- fast batched GPU inference for person, organization, and location names.",
    tech: "Fine-tuned XLM-RoBERTa token classification",
    commands: ["extract-entities --extractor nerd"],
    links: { model: "#", code: "#" },
  },
  {
    name: "pyprompt",
    role: "AI/ML",
    description:
      "LLM prompt runner for structured extraction -- entities and events (plus memberships: clubs, gyms, accounts the recipient belongs to) from email bodies in one call per email. Slowest, most flexible. Also reads email signatures (below).",
    tech: "OpenAI-compatible LLM + prompt packs",
    commands: ["extract-llm", "extract-entities --extractor llm", "extract-events --llm"],
    links: { code: "#" },
  },
  {
    name: "email signatures",
    role: "AI/ML",
    description:
      "Who each sender works for, in which unit, and how to reach them. First pass (rules): bulk mail is skipped, and the last lines the sender wrote are only sent on when someone may be signing off (a farewell phrase, the sender's name, an NER person) and there is something to learn (an organization, phone, website or other email address) -- about 5% of a mailbox. The multilingual word lists are one file (signature_cues.py). The LLM then decides whether it's really an email signature and copies out company → division → department, title, phone, email, website and address; code checks every value is verbatim, the signer is the sender, and it isn't a brand. Each address's city comes from the gazetteer (never guessed), and phones keep a country only when the number states one. A sender's known email signature is reused without another call. Review on the Entities page's Email signatures tab: fix labels in the text and accept, correct, reject or add relationships. Details: docs/entities.md §7.",
    tech: "Gate + pyprompt signature pack (local LLM)",
    commands: ["extract-signatures", "resolve-entities"],
    links: { code: "#" },
  },
  {
    name: "cipher-names",
    role: "Parser",
    description:
      "Name parsing, transliteration, nicknames, and blocking keys behind entity resolution: candidates are scored Fellegi-Sunter style with a per-signal explanation, so every match can be reviewed.",
    tech: "Rule-based name matching, no ML",
    commands: ["resolve-entities"],
    links: { code: "#" },
  },
  {
    name: "cipher-places",
    role: "Parser",
    description:
      "Offline gazetteer: place mentions resolve to shared country / state / city / region entities using the text around each mention; ambiguous names stay unresolved.",
    tech: "Offline gazetteer index (cipher-places-build)",
    commands: ["resolve-locations"],
    links: { code: "#" },
  },
  {
    name: "pygraph",
    role: "AI/ML",
    description:
      "Whole-graph analytics on CPU: two-level communities, PageRank, betweenness, a layout and outlier scores with plain-language reasons, plus suggested owners for unowned addresses. Shown on the Graph page's whole-dataset view.",
    tech: "igraph · Leiden · FastRP + isolation forest",
    commands: ["graph-analytics"],
    links: { code: "#" },
  },
];

// Analyst-facing resolution terms -- keep in sync with docs/glossary.md "Resolution workflow".
const RESOLUTION_TERMS: [string, string][] = [
  ["Mention", "One occurrence of a name or identifier in a file — “Dell” in one email’s From header."],
  [
    "Name group",
    "Every unresolved mention of one name, counted together — “dell”: 639 mentions. One decision covers all of them.",
  ],
  ["Entity", "The single record for the real person, organization, location or identifier that mentions point at."],
  ["Auto-created entity", "An entity the resolver made for a name that matched nothing. Check it on the Verify tab."],
  [
    "Verify",
    "Keep an auto-created entity as a real one. Edit fixes its name. Each row lists the entities it may duplicate: merge folds it in (its name becomes an alias), keep apart says they differ.",
  ],
  [
    "Resolution",
    "A suggestion that a name group is a given entity, scored by the resolver, waiting for your decision.",
  ],
  [
    "Accept / Reject",
    "Take the suggested resolution (all the name’s mentions resolve to that entity) or say it is wrong.",
  ],
  ["Create new entity", "Make a new person, organization or location from the name group and resolve it there."],
  ["Not an entity", "Discard the name group — a slogan, a greeting, parser junk."],
];

function SectionEyebrow({ children }: { children: ReactNode }) {
  return <span className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wide">{children}</span>;
}

function ServiceLink({ href, label, icon }: { href: string; label: string; icon: ReactNode }) {
  return (
    <a
      href={href}
      title={`${label} -- placeholder link, wire up when pinned down`}
      className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-[11px] font-mono text-muted-foreground transition-colors hover:border-primary/50 hover:bg-primary/10 hover:text-primary"
    >
      {icon}
      {label}
    </a>
  );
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
      { title: "pyarchive", subtitle: "unpack archives", variant: "default" },
      { title: "pyxberg · pyparse", subtitle: "text", variant: "ml" },
      { title: "pyocr", subtitle: "OCR", variant: "ml" },
    ],
  },
  {
    stage: "Embed",
    nodes: [
      { title: "clir", subtitle: "text embeddings", variant: "ml" },
      { title: "setfitcv", subtitle: "image embeddings", variant: "ml" },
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
    <div className="max-w-400 mx-auto px-6 relative pb-24 pt-5">
      <PageHeader
        eyebrow="Documentation"
        value="Platform overview"
        icon={<Braces size={14} className="text-primary/80" />}
      />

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
                      className="font-mono text-[11px] font-normal text-muted-foreground"
                    >
                      {s}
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

      {/* File types */}
      <section className="py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <FileText size={16} className="text-primary" />
          <SectionEyebrow>What it ingests</SectionEyebrow>
        </div>
        <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
          Eight broad categories, each with its own parser and its own downstream enrichment. Extensions shown are
          representative, not exhaustive.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {FILETYPES.map((ft) => (
            <Card key={ft.name} className="ring-foreground/10">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-foreground">
                  <span className="text-primary">{ft.icon}</span>
                  {ft.name}
                </CardTitle>
                <CardDescription>{ft.description}</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <div className="flex flex-wrap gap-1.5">
                  {ft.extensions.map((ext) => (
                    <span
                      key={ext}
                      className="rounded border border-border bg-foreground/[0.03] px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                    >
                      {ext}
                    </span>
                  ))}
                </div>
                <div className="border-t border-dashed border-border pt-2.5 font-mono text-[11px] text-muted-foreground">
                  handled by <span className="font-semibold text-primary">{ft.handler}</span>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      </section>

      <Separator />

      {/* Analytics services */}
      <section id="analytics" className="scroll-mt-16 py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <Box size={16} className="text-primary" />
          <SectionEyebrow>Analytics services</SectionEyebrow>
        </div>
        <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
          Each service is independently deployable and does exactly one job. Run them with the listed{" "}
          <span className="font-mono text-xs text-foreground">cipher</span> commands (order and flags in{" "}
          <span className="font-mono text-xs text-foreground">docs/running-analytics.md</span>
          ); from a dataset page you can request the ones that haven&apos;t run. Model / code links are placeholders.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {ANALYTICS.map((svc) => (
            <Card key={svc.name} className={cn("ring-foreground/10", svc.engines && "sm:col-span-2")}>
              <CardHeader>
                <div className="flex items-start justify-between gap-2">
                  <CardTitle className="font-mono text-foreground">{svc.name}</CardTitle>
                  <Badge
                    className={cn(
                      "font-mono text-[11px] uppercase tracking-wide",
                      svc.role === "AI/ML"
                        ? "border-annotation/40 bg-annotation/10 text-annotation"
                        : "border-foreground/15 bg-foreground/5 text-muted-foreground"
                    )}
                    variant="outline"
                  >
                    {svc.role}
                  </Badge>
                </div>
                <CardDescription>{svc.description}</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <div className="rounded-md border border-border bg-foreground/[0.03] px-2.5 py-2 font-mono text-[11px] text-muted-foreground">
                  {svc.tech}
                </div>
                {svc.engines && (
                  <div className="flex flex-col gap-2">
                    <p className="text-xs font-medium text-foreground">When to use which</p>
                    <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                      {svc.engines.map((engine) => (
                        <div
                          key={engine.name}
                          className="flex flex-col gap-1.5 rounded-md border border-border px-3 py-2.5 text-xs"
                        >
                          <span className="font-mono text-foreground">{engine.name}</span>
                          <span className="text-[11px] text-muted-foreground">{engine.runs}</span>
                          <p className="text-muted-foreground">
                            <span className="text-foreground">Use for: </span>
                            {engine.useFor}
                          </p>
                          <p className="text-muted-foreground">
                            <span className="text-foreground">Weaker on: </span>
                            {engine.weakerOn}
                          </p>
                        </div>
                      ))}
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      Unsure? Run the default (Indra OCR) on a sample dataset and read a few OCR&apos;d files; if text
                      is garbled or tables are scrambled, use jina-ocr-v1 for that data. Details:
                      docs/running-analytics.md, “OCR”.
                    </p>
                  </div>
                )}
                <div className="flex flex-wrap gap-1.5">
                  {svc.commands.map((command) => (
                    <span
                      key={command}
                      className="rounded border border-border px-1.5 py-0.5 font-mono text-[11px] text-foreground"
                    >
                      cipher {command}
                    </span>
                  ))}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {svc.links.model && <ServiceLink href={svc.links.model} label="Model" icon={<Box size={12} />} />}
                  {svc.links.code && <ServiceLink href={svc.links.code} label="Code" icon={<Code2 size={12} />} />}
                </div>
              </CardContent>
            </Card>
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
            <FlowNode title="filetyper" subtitle="stage: type + hash" variant="ml" />

            <ArrowDown size={14} className="text-muted-foreground" />

            <div className="w-full rounded-xl border border-dashed border-border p-4">
              <p className="mb-3 text-center font-mono text-[11px] text-muted-foreground">
                optional analytics -- chosen per dataset
              </p>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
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

      <Separator />

      {/* Ontology */}
      <section className="py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <Share2 size={16} className="text-primary" />
          <SectionEyebrow>Ontology</SectionEyebrow>
        </div>
        <p className="mb-3 max-w-2xl text-sm text-muted-foreground">
          A dataset is triaged into <span className="text-foreground">entities</span> and typed{" "}
          <span className="text-foreground">relationships</span> between them. Every entity is a thin node (the{" "}
          <a href="#schemas" className="font-mono text-xs text-primary hover:underline">
            Entity
          </a>{" "}
          schema below) plus one detail row for its type.
        </p>
        <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
          A{" "}
          <Badge variant="outline" className="border-annotation/40 bg-annotation/10 text-[11px] text-annotation">
            mention
          </Badge>{" "}
          is evidence that an entity has one attribute value — <span className="font-mono text-xs">phone number</span> →{" "}
          <span className="font-mono text-xs text-foreground">selector.value</span>,{" "}
          <span className="font-mono text-xs">a name</span> →{" "}
          <span className="font-mono text-xs text-foreground">person.name</span>,{" "}
          <span className="font-mono text-xs">an address</span> →{" "}
          <span className="font-mono text-xs text-foreground">location.address</span> — anchored at a span in a
          document, image, or structured field. Not every mention resolves to an entity: a bare place or facility name
          with no coordinates stays unresolved until it is geolocated. Full reference:{" "}
          <Link href="/docs/ontology" className="text-primary hover:underline">
            ontology
          </Link>
          .
        </p>

        <Link
          href="/docs/ontology"
          className="group flex items-center gap-4 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40"
        >
          <Share2 size={20} className="shrink-0 text-primary" />
          <div className="min-w-0 flex-1">
            <div className="text-sm font-semibold text-foreground">Ontology reference</div>
            <p className="mt-0.5 text-sm text-muted-foreground">
              Every entity type and relationship type, grouped by meaning, each with a description and a worked example:
              interaction, affiliation and ownership, identity, family, co-occurrence, places and events.
            </p>
          </div>
          <ArrowRight
            size={16}
            className="shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
          />
        </Link>
      </section>

      <Separator />

      {/* Resolution workflow */}
      <section id="resolution" className="scroll-mt-16 py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <Workflow size={16} className="text-primary" />
          <SectionEyebrow>Resolution workflow</SectionEyebrow>
        </div>
        <p className="mb-4 max-w-2xl text-sm text-muted-foreground">
          How extracted names become entities, in the words the Entities page uses.{" "}
          <b className="text-foreground">Verify</b> auto-created entities first, then{" "}
          <b className="text-foreground">Resolve</b> names to them.
        </p>
        <dl className="max-w-3xl divide-y divide-border/60 rounded-lg border border-border">
          {RESOLUTION_TERMS.map(([term, meaning]) => (
            <div key={term} className="flex flex-col gap-1 px-3.5 py-2.5 sm:flex-row sm:gap-4">
              <dt className="text-sm font-medium text-foreground sm:w-48 sm:shrink-0">{term}</dt>
              <dd className="text-sm text-muted-foreground">{meaning}</dd>
            </div>
          ))}
        </dl>
        <Link
          href="/entities/resolution-guide"
          className="mt-3 inline-flex items-center gap-1 text-sm text-primary hover:underline"
        >
          Step-by-step guide <ArrowRight size={13} />
        </Link>
      </section>

      <Separator />

      {/* Schemas */}
      <section id="schemas" className="scroll-mt-16 py-10">
        <div className="mb-1 flex items-center gap-2.5">
          <Braces size={16} className="text-primary" />
          <SectionEyebrow>Schemas</SectionEyebrow>
        </div>
        <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
          The shapes a dataset decomposes into, read live from the API: every field, its type and its description come
          from the Pydantic models every service shares, so this is always the version running. Expand an object, list
          or enum to see what is inside; <span className="font-mono text-xs text-annotation">amber keys</span> are model
          output (embeddings, scores, confidences), and <span className="text-destructive">*</span> marks a required
          field.
        </p>
        <SchemaBrowser />
      </section>

      <Separator />

      <div className="flex flex-wrap items-center justify-between gap-2 py-6 font-mono text-[11px] text-muted-foreground">
        <span>cipher/ -- UV workspace monorepo</span>
        <a href="/faq" className="inline-flex items-center gap-1.5 hover:text-primary">
          <HelpCircle size={12} />
          More questions? See the FAQ
        </a>
      </div>
    </div>
  );
}
