import {
  Binary,
  Cpu,
  FileText,
  FolderInput,
  GitMerge,
  ImageIcon,
  Languages,
  ScanText,
  type LucideIcon,
} from "lucide-react";

/** The analytics services the docs describe, by pipeline stage (`/docs/analytics`; the overview links into it). */

export type Service = {
  name: string;
  role: "AI/ML" | "Parser" | "Library";
  description: string;
  tech: string;
  /** `cipher` CLI commands that run it -- see docs/running-analytics.md. */
  commands: string[];
  /** Interchangeable engines and when to pick each (rendered as "When to use which"). */
  engines?: {
    name: string;
    runs: string;
    useFor: string;
    weakerOn: string;
  }[];
};

export const ANALYTICS: Service[] = [
  {
    name: "filetyper",
    role: "AI/ML",
    description:
      "Works out what each file really is: by the bytes it starts with, then by its name, and with Google's Magika model when neither is enough. Every file goes through it first.",
    tech: "Magika (AI-based file identification)",
    commands: ["load-files"],
  },
  {
    name: "pyxberg",
    role: "AI/ML",
    description:
      "Takes the text out of documents and notes which PDF pages are only a picture, so that OCR reads just those. It has two simpler OCR engines of its own (--ocr-backend) for computers without a GPU.",
    tech: "Kreuzberg (+ optional EasyOCR / Tesseract)",
    commands: ["extract-text"],
  },
  {
    name: "pyparse",
    role: "Parser",
    description:
      "Reads emails, contact cards and calendars, and takes the images out of PDF, Office and OpenDocument files, old .doc, .ppt and .xls included. Drawings (EMF, WMF) become PNG images.",
    tech: ".eml · .msg · .vcf · .ics · PDF / Office images",
    commands: ["extract-text", "extract-images", "extract-contact-entities", "extract-events"],
  },
  {
    name: "pyocr",
    role: "AI/ML",
    description:
      "Reads scanned PDF pages and images that show text, page by page, tables included. It keeps where each piece of text sits, so the viewer can show it over the page and you can correct it there.",
    tech: "Indra OCR (ONNX, in-process)",
    commands: ["ocr"],
    engines: [
      {
        name: "Indra OCR",
        runs: "CPU · inside the step, no server, no GPU · OpenRAIL-M weights (free under $20M revenue)",
        useFor:
          "Clean printed scans and screenshots in bulk, CPU-only hosts, quick top-up runs. Latin, Cyrillic, Greek, CJK, Arabic / Persian / Hebrew, Indic scripts, Thai and more.",
        weakerOn:
          "Handwriting, degraded scans, merged-cell or unruled tables, charts (read as cell grids). No figure captions.",
      },
    ],
  },
  {
    name: "pyvllm",
    role: "AI/ML",
    description:
      "Every local model on one vLLM install, each its own server on localhost: the LLM behind chat, pyprompt and identity-document reading; and a second copy for translation. Steps that need a model start and stop it.",
    tech: "vLLM · Gemma 4 E4B",
    commands: ["translate", "extract-llm"],
  },
  {
    name: "detect-language",
    role: "AI/ML",
    description:
      "Tells the language of every passage of text, on the processor. Codes and tables of numbers are rarely taken for a foreign language.",
    tech: "fastText lid.176 (lingua with --detector lingua)",
    commands: ["detect-language"],
  },
  {
    name: "translate",
    role: "AI/ML",
    description:
      "Translates text into English, for a whole dataset in advance or for one search result or file when you ask. A passage is translated only once, however often it appears. Documents, emails, PDFs and Office files get an English version, and you can review and correct every translation.",
    tech: "Gemma 4 E4B on pyvllm · pyprompt translate pack",
    commands: ["translate"],
  },
  {
    name: "clir",
    role: "AI/ML",
    description:
      "Turns each passage of text into numbers that stand for its meaning, in many languages, so that search can find passages by what they say.",
    tech: "Jina multilingual embeddings",
    commands: ["embed-text"],
  },
  {
    name: "setfitcv",
    role: "AI/ML",
    description:
      "Turns each image into numbers that stand for what it shows, so that images can be found by a description or by another image. It also reads the locations saved in photos, picks out images worth reading, and can learn your own tags from images you have tagged.",
    tech: "CLIP (image/text joint embedding)",
    commands: ["embed-images", "extract-locations", "train-image-heads", "score-image-heads"],
  },
  {
    name: "face",
    role: "AI/ML",
    description:
      "Finds every face, then compares it with known people and groups the rest. When you mark something as not a face, look-alikes are rejected too. People in the same photo are linked.",
    tech: "InsightFace",
    commands: ["detect-faces", "match-faces", "cluster-faces", "reject-similar-faces", "link-face-cooccurrence"],
  },
  {
    name: "pyalpr",
    role: "AI/ML",
    description:
      "Looks for vehicles first, so that signs and screenshots aren't mistaken for plates, then reads their license plates. Plates it is sure of are saved, and the rest are suggestions.",
    tech: "YOLO vehicle + plate detection · plate OCR",
    commands: ["detect-plates"],
  },
  {
    name: "find-emblems",
    role: "AI/ML",
    description:
      "Picks out images that look like a logo, crest, seal, patch or flag, reads the name in them, and suggests which organization or club they belong to. Suggestions wait for review, and emblems never add links to the graph.",
    tech: "CLIP score · perceptual hash · Indra OCR",
    commands: ["find-emblems", "match-emblems"],
  },
  {
    name: "pyiddoc",
    role: "AI/ML",
    description:
      "Reads passports, identity cards, residence permits, visas and driving licences. The code lines at the bottom of a passport hold check digits, which show whether they were read correctly; those values win over what the language model reads from the printed fields. Each document is then matched to a person.",
    tech: "MRZ parser + check digits (no model) · Indra OCR · Gemma 4",
    commands: ["read-identity-documents"],
  },
  {
    name: "pyarchive",
    role: "Parser",
    description:
      "Unpacks archives safely, including archives inside archives. Zip and tar are read directly, and everything else by 7-Zip without access to the rest of the computer. Copies, and archives made to fill the disk, are skipped. Encrypted ones are tried with each password in the passwords file.",
    tech: "Python stdlib · sandboxed 7-Zip",
    commands: ["extract-archives"],
  },
  {
    name: "pytabular",
    role: "Parser",
    description:
      "Looks through spreadsheets, however messy, and works out what each column holds, such as names, dates of birth, addresses or phone numbers, and how the values in a row belong together. Nothing is saved until someone confirms the columns on the Tables page.",
    tech: "Column profiling + typing, no LLM",
    commands: ["map-tables", "emit-tables"],
  },
  {
    name: "pyselectors",
    role: "Parser",
    description:
      "Finds phone numbers, email addresses, bank accounts, passport numbers and other identifiers by their pattern, checks that they are valid, and uses the words around them to be sure. No AI is involved. It takes about 1 ms per document.",
    tech: "Pattern packs, no ML",
    commands: ["extract-selectors"],
  },
  {
    name: "pygliner",
    role: "AI/ML",
    description:
      "Finds names and how they are connected, in many languages, using the entity and relationship types on the Ontology page.",
    tech: "GLiNER2.5",
    commands: ["extract-entities --extractor gliner"],
  },
  {
    name: "nerd",
    role: "AI/ML",
    description:
      "Finds the names of people, organizations and places in many languages. It was trained for just that, so it is fast.",
    tech: "Fine-tuned XLM-RoBERTa token classification",
    commands: ["extract-entities --extractor nerd"],
  },
  {
    name: "pyprompt",
    role: "AI/ML",
    description:
      "Asks the language model to read a file and answer in a fixed form: names, events and memberships in emails, email signatures, and short summaries. It is the slowest way to read files and the most flexible.",
    tech: "OpenAI-compatible LLM + prompt packs",
    commands: ["extract-llm", "extract-entities --extractor llm", "extract-events --llm", "summarize"],
  },
  {
    name: "extract-signatures",
    role: "AI/ML",
    description:
      "Picks out the few emails whose ending is worth reading, about 5% of a mailbox. The language model then copies out the company, title, phone, email, website and address, and each is checked against the text. You review them on the Entities page.",
    tech: "Gate + pyprompt signature pack (local LLM)",
    commands: ["extract-signatures", "resolve-entities"],
  },
  {
    name: "cipher-names",
    role: "Library",
    description:
      "Name parsing, transliteration, nicknames, and blocking keys behind entity resolution: candidates are scored Fellegi-Sunter style with a per-signal explanation, so every match can be reviewed.",
    tech: "Rule-based name matching, no ML",
    commands: ["resolve-entities"],
  },
  {
    name: "cipher-places",
    role: "Library",
    description:
      "Offline gazetteer: place mentions resolve to shared country / state / city / region entities using the text around each mention; ambiguous names stay unresolved.",
    tech: "Offline gazetteer index (cipher-places-build)",
    commands: ["resolve-locations"],
  },
  {
    name: "pygraph",
    role: "AI/ML",
    description:
      "Whole-graph analytics on CPU: two-level communities, PageRank, betweenness, a layout and outlier scores with plain-language reasons, plus suggested owners for unowned addresses. Shown on the Graph page's whole-dataset view.",
    tech: "igraph · Leiden · FastRP + isolation forest",
    commands: ["graph-analytics"],
  },
];

export const SERVICES: Record<string, Service> = Object.fromEntries(ANALYTICS.map((svc) => [svc.name, svc]));

/** The services by pipeline stage, in the overview's order; every service in ANALYTICS appears once. */
export const STAGES: { id: string; title: string; icon: LucideIcon; description: string; services: string[] }[] = [
  {
    id: "stage",
    title: "Stage",
    icon: FolderInput,
    description: "Type and hash every file, and unpack archives into their members.",
    services: ["filetyper", "pyarchive"],
  },
  {
    id: "extract",
    title: "Extract",
    icon: FileText,
    description: "Text and structure out of documents, emails, contacts and calendars, and OCR for scans.",
    services: ["pyxberg", "pyparse", "pyocr"],
  },
  {
    id: "embed",
    title: "Embed",
    icon: Binary,
    description: "Vectors for semantic text search and for image search and tagging.",
    services: ["clir", "setfitcv"],
  },
  {
    id: "languages",
    title: "Languages",
    icon: Languages,
    description: "The language of every chunk, and English translations of the rest.",
    services: ["detect-language", "translate"],
  },
  {
    id: "images",
    title: "Images",
    icon: ImageIcon,
    description: "Faces, license plates, identity documents and emblems in photos and scans.",
    services: ["face", "pyalpr", "pyiddoc", "find-emblems"],
  },
  {
    id: "mentions",
    title: "Find mentions",
    icon: ScanText,
    description: "Identifiers, names, events, email signatures and table columns, as mentions to resolve.",
    services: ["pyselectors", "nerd", "pygliner", "pyprompt", "extract-signatures", "pytabular"],
  },
  {
    id: "resolve",
    title: "Resolve",
    icon: GitMerge,
    description: "Mentions into entities and places, and whole-graph analytics on the result.",
    services: ["cipher-names", "cipher-places", "pygraph"],
  },
  {
    id: "models",
    title: "Local models",
    icon: Cpu,
    description: "The model server the LLM, translation and GPU OCR steps share.",
    services: ["pyvllm"],
  },
];
