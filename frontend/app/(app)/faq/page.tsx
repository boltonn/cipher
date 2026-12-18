"use client";

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { PageHeader } from "@/components/page-header";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import type { IconComponent } from "@/types/common";
import {
  ArrowUpRight,
  ClipboardCheck,
  Database,
  HelpCircle,
  MessageSquare,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

interface FaqLink {
  label: string;
  href: string;
}

interface FaqEntry {
  question: string;
  answer: string;
  links?: FaqLink[];
}

interface FaqCategory {
  title: string;
  icon: IconComponent;
  items: FaqEntry[];
}

const CATEGORIES: FaqCategory[] = [
  {
    title: "Getting started",
    icon: Sparkles,
    items: [
      {
        question: "I've got a new batch of data. How do I get it into Cipher?",
        answer:
          "Create a dataset on the Datasets page and upload the files (or point it at where they live). Then use the request form to choose the analytics to run -- text extraction, OCR, faces, entities, translation and so on. The request goes to an admin, who runs the steps from the dataset's processing page.",
        links: [{ label: "Datasets", href: "/datasets" }],
      },
      {
        question: "What kinds of files does it handle?",
        answer:
          "Email, documents, calendars, images, spreadsheets and archives (unpacked, including archives inside archives). A file of unknown type is still hashed and listed, so nothing silently drops out of a dataset.",
        links: [{ label: "What it ingests", href: "/docs/data" }],
      },
      {
        question: "What AI/ML models does Cipher use?",
        answer:
          "All of them run on your own servers by default: Magika to identify file types, Indra OCR or jina-ocr-v1 to read scans, Jina embeddings for multilingual semantic search, CLIP for images, InsightFace for faces, GLiNER and a fine-tuned XLM-RoBERTa model to find names, fastText to detect languages, and Gemma 4 (served by vLLM) for chat, translation and summaries. An admin can point the language model at a hosted provider instead; the passages it reads are then sent to that provider.",
        links: [{ label: "Analytics", href: "/docs/analytics" }],
      },
    ],
  },
  {
    title: "Access",
    icon: ShieldCheck,
    items: [
      {
        question: "Who can see a dataset?",
        answer:
          "Its members, and admins, who see every dataset. An admin grants membership, and it's all or nothing: there are no per-dataset roles. A few open datasets, such as shared reference decks, can be read by everyone but changed only by their members. An admin can also mark a dataset discoverable: people who aren't members then see it listed with a lock, so they know it exists, but can't open it. Turn on All discoverable datasets in a page's dataset picker and your results still come only from datasets you can open, but the page also names the discoverable datasets that have a match too (\"Also found in…\") without showing any of their data. That check covers keyword search, face and image similarity and entity names, not semantic search. The database enforces all of this everywhere, chat included.",
      },
      {
        question: "What does a lock on a dataset mean?",
        answer:
          "The dataset is discoverable but you aren't a member, so you can see that it exists but not open it. Ask an admin for access. Person and organization pages work the same way: \"131 more faces you don't have access to\" counts evidence held in datasets you can't open, and names the discoverable ones, without showing any of it.",
      },
    ],
  },
  {
    title: "Search",
    icon: Search,
    items: [
      {
        question: "Keyword, semantic or hybrid -- which should I use?",
        answer:
          'Keyword for exact names, numbers and phrases. Semantic when the wording won\'t match, such as "emails about moving money offshore". Hybrid ranks by both and is the right default.',
        links: [{ label: "Text search", href: "/search/text" }],
      },
      {
        question: "Can I search across languages?",
        answer:
          "Yes. Semantic search is multilingual, so an English query finds Russian or Arabic passages. Any non-English result can be translated on the spot from the search results or the file viewer.",
        links: [{ label: "Text search", href: "/search/text" }],
      },
    ],
  },
  {
    title: "Review",
    icon: ClipboardCheck,
    items: [
      {
        question: "What do Verify and Resolve mean on the Entities page?",
        answer:
          "Verify: check that a name the model pulled from the text really is a person, organization or place. Resolve: decide which existing entity a name belongs to, or create a new one. Verify first.",
        links: [
          { label: "Entities", href: "/entities" },
          { label: "Resolution guide", href: "/entities/resolution-guide" },
        ],
      },
      {
        question: "How can I tell what a person confirmed from what a model produced?",
        answer:
          "Model output is always amber: detected faces, extracted names, suggested tags, OCR boxes, matches and scores. Anything without amber came from the data itself or was entered or confirmed by an analyst -- a box someone drew or relabelled turns indigo, and a face shows Verified rather than Matched. Cyan only marks search hits.",
      },
    ],
  },
  {
    title: "Chat",
    icon: MessageSquare,
    items: [
      {
        question: "What can chat do?",
        answer:
          "It researches a question the way an analyst would, choosing its own steps: search text (keyword, semantic or hybrid, filtered by people, dates and tags), find files by name or folder, look up people, organizations, places and identifiers such as emails and phone numbers, follow connections in the graph, search events and images, read files and entity profiles in full, and count emails or events over time. It can also read files you attach, find the people in an attached photo, ask you which of two people you mean, and file merges or address links as suggestions. Every answer cites its sources and shows the searches it ran, with Open all in search to check them.",
        links: [{ label: "Agentic tools", href: "/docs/tools" }],
      },
      {
        question: "What data can chat see?",
        answer:
          "Only the datasets selected in the header, and only those you're a member of -- the same rule as the rest of the app, enforced by the database, so it can't read or mention anything you couldn't open yourself. Besides that, it sees files you attach to a message; those stay with that chat and are never added to a dataset.",
        links: [{ label: "Chat", href: "/chat" }],
      },
      {
        question: "Can chat change my data?",
        answer:
          "No. A merge or address link it finds is filed as a suggestion for you to accept or reject, and tags are only applied by you.",
      },
    ],
  },
  {
    title: "Data",
    icon: Database,
    items: [
      {
        question: "The same file is in two datasets. Is it processed twice?",
        answer:
          "No. Results that depend only on the content -- text, faces, entities -- are stored once and shared by every dataset holding a copy. Corrections are shared the same way.",
      },
    ],
  },
];

function matches(item: FaqEntry, query: string): boolean {
  return item.question.toLowerCase().includes(query) || item.answer.toLowerCase().includes(query);
}

export default function FaqPage() {
  const [query, setQuery] = useState("");

  const filteredCategories = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return CATEGORIES;
    return CATEGORIES.map((category) => ({
      ...category,
      items: category.items.filter((item) => matches(item, q)),
    })).filter((category) => category.items.length > 0);
  }, [query]);

  return (
    <div className="max-w-400 mx-auto px-6 relative pb-20 pt-5">
      <PageHeader
        eyebrow="FAQ"
        value="Frequently asked questions"
        icon={<HelpCircle className="h-3.5 w-3.5 text-primary/80" />}
      />

      <div className="w-full max-w-3xl">
        <SearchBarShell className="mb-10" icon={<Search size={18} strokeWidth={1.5} />}>
          <SearchInput ariaLabel="Search the FAQ" placeholder="Search the FAQ..." value={query} onSearch={setQuery} />
        </SearchBarShell>

        {filteredCategories.length === 0 ? (
          <p className="text-sm text-muted-foreground">No questions match &ldquo;{query}&rdquo;.</p>
        ) : (
          <div className="space-y-10">
            {filteredCategories.map((category) => (
              <section key={category.title}>
                <div className="flex items-center gap-2 mb-2 text-foreground">
                  <category.icon className="h-4 w-4 text-primary" />
                  <h2 className="text-sm font-semibold">{category.title}</h2>
                </div>
                <Accordion type="multiple" className="rounded-lg border border-border bg-sidebar/40 px-4">
                  {category.items.map((item) => (
                    <AccordionItem key={item.question} value={item.question}>
                      <AccordionTrigger className="text-foreground">{item.question}</AccordionTrigger>
                      <AccordionContent>
                        <p>
                          {item.answer}
                          {item.links && (
                            <>
                              {" "}
                              See{" "}
                              {item.links.map((link, index) => (
                                <span key={link.href}>
                                  {index > 0 && " and "}
                                  <Link
                                    href={link.href}
                                    className="whitespace-nowrap text-foreground underline decoration-border underline-offset-4 transition-colors hover:text-primary hover:decoration-primary"
                                  >
                                    {link.label}
                                    <ArrowUpRight className="ml-0.5 inline h-3 w-3 align-baseline" />
                                  </Link>
                                </span>
                              ))}
                              .
                            </>
                          )}
                        </p>
                      </AccordionContent>
                    </AccordionItem>
                  ))}
                </Accordion>
              </section>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
