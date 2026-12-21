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
      "Types every file by combining filetype heuristics with Google's Magika where heuristics lack specificity -- the first stop for every ingested file.",
    tech: "Magika (AI-based file identification)",
    commands: ["load-files"],
  },
  {
    name: "pyxberg",
    role: "AI/ML",
    description:
      "Rust-based document text extraction. Records which PDF pages are image-based so the OCR step reads just those; inline EasyOCR / Tesseract is only an offline fallback (--ocr-backend) when no GPU is available.",
    tech: "Kreuzberg (+ optional EasyOCR / Tesseract)",
    commands: ["extract-text"],
  },
  {
    name: "pyparse",
    role: "Parser",
    description:
      "Structured parsing for email, contacts and calendars, and the images inside PDF, Office and OpenDocument files (old .doc/.ppt/.xls included; EMF/WMF become PNG).",
    tech: ".eml · .msg · .vcf · .ics · PDF / Office images",
    commands: ["extract-text", "extract-images", "extract-contact-entities", "extract-events"],
  },
  {
    name: "pyocr",
    role: "AI/ML",
    description:
      "Reads image-based PDF pages and text-bearing images into the file's extracted text, page by page, tables included. Two engines behind one step: Indra OCR by default, or jina-ocr-v1 with --engine jina (Engine on the request form). Indra keeps where each text block sits, so the viewer can draw it over the page and OCR text can be corrected in place. Files already OCR'd aren't re-read by a later run with the other engine.",
    tech: "Indra OCR (ONNX, in-process) · jina-ocr-v1 (via pyvllm)",
    commands: ["ocr", "ocr --engine jina"],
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
  },
  {
    name: "detect-language",
    role: "AI/ML",
    description:
      "The language of every text chunk, on CPU: what the search language filter uses and what translate sends. Junk text (codes, tables of numbers) is rarely mistaken for a foreign language.",
    tech: "fastText lid.176 (lingua with --detector lingua)",
    commands: ["detect-language"],
  },
  {
    name: "translate",
    role: "AI/ML",
    description:
      "Non-English text into English: ahead of time for a whole dataset, or on request from a search hit or an open file. Cached by passage, so repeats cost nothing. Documents, emails, PDFs and office files get an English view (right-to-left scans go through OCR first); translations can be reviewed and corrected.",
    tech: "Gemma 4 E4B on pyvllm · pyprompt translate pack",
    commands: ["translate"],
  },
  {
    name: "clir",
    role: "AI/ML",
    description:
      "Multilingual text embedding for document and email chunks -- the semantic half of hybrid search, across languages.",
    tech: "Jina multilingual embeddings",
    commands: ["embed-text"],
  },
  {
    name: "setfitcv",
    role: "AI/ML",
    description:
      "CLIP image embedding -- powers image-to-image and text-to-image search, reads EXIF GPS into locations, and filters which images are worth OCR. Tag heads: train one small classifier per analyst tag on the stored embeddings, then score every image with it.",
    tech: "CLIP (image/text joint embedding)",
    commands: ["embed-images", "extract-locations", "train-image-heads", "score-image-heads"],
  },
  {
    name: "face",
    role: "AI/ML",
    description:
      "Face detection and embedding across every image, then matching to known persons and clustering the rest into new ones. Faces marked “not a face” auto-reject their look-alikes; people sharing a photo get appears_in_photo_with edges.",
    tech: "InsightFace",
    commands: ["detect-faces", "match-faces", "cluster-faces", "reject-similar-faces", "link-face-cooccurrence"],
  },
  {
    name: "pyalpr",
    role: "AI/ML",
    description:
      "License plates on vehicles in photos. A vehicle detector gates out signs and screenshots first; confident reads become license_plate selectors, the rest stay as suggestions.",
    tech: "YOLO vehicle + plate detection · plate OCR",
    commands: ["detect-plates"],
  },
  {
    name: "find-emblems",
    role: "AI/ML",
    description:
      "Logos, crests, seals, patches and flags among the images (mostly ones saved from inside documents): CLIP scores pick the emblems, OCR reads their wordmarks, and owners -- organizations or clubs -- are proposed by the name read or by looking like emblems already assigned. Proposals wait for review; emblems never add graph relationships.",
    tech: "CLIP score · perceptual hash · Indra OCR",
    commands: ["find-emblems", "match-emblems"],
  },
  {
    name: "pyiddoc",
    role: "AI/ML",
    description:
      "Passports, ID cards, residence permits, visas and driving licences in images and PDFs. Candidates are found by MRZ, document words or CLIP score; the machine-readable zone is parsed and its check digits verified, and the local LLM reads the printed fields -- checked MRZ values win. Each document becomes a structured record that resolve-entities matches to a person.",
    tech: "MRZ parser + check digits (no model) · Indra OCR · Gemma 4",
    commands: ["read-identity-documents"],
  },
  {
    name: "pyarchive",
    role: "Parser",
    description:
      "Safe, streaming archive extraction: zip and tar in-process, everything else by 7-Zip in a sandbox. Nested archives unpack pass by pass; duplicates, zip bombs and self-containing archives are skipped; encrypted members are tried with each password in the passwords file.",
    tech: "Python stdlib · sandboxed 7-Zip",
    commands: ["extract-archives"],
  },
  {
    name: "pytabular",
    role: "Parser",
    description:
      "Profiles messy spreadsheets and delimited files without loading them whole, types each column onto the ontology (names, dates of birth, addresses, phones, amounts, …) and proposes entities per row and the relationships between them. Analysts verify the mapping on the Tables page before anything is written.",
    tech: "Column profiling + typing, no LLM",
    commands: ["map-tables", "emit-tables"],
  },
  {
    name: "pyselectors",
    role: "Parser",
    description:
      "Deterministic extraction of strong identifiers -- phone, email, IBAN, passport, IMEI, crypto address, … -- normalized, validated, and context-scored. About 1 ms per document.",
    tech: "Pattern packs, no ML",
    commands: ["extract-selectors"],
  },
  {
    name: "pygliner",
    role: "AI/ML",
    description:
      "Zero-shot, multilingual entity and relation extraction; labels come from the ontology at inference time.",
    tech: "GLiNER2.5",
    commands: ["extract-entities --extractor gliner"],
  },
  {
    name: "nerd",
    role: "AI/ML",
    description:
      "Supervised multilingual named-entity recognition -- fast batched GPU inference for person, organization, and location names.",
    tech: "Fine-tuned XLM-RoBERTa token classification",
    commands: ["extract-entities --extractor nerd"],
  },
  {
    name: "pyprompt",
    role: "AI/ML",
    description:
      "LLM prompt runner for structured extraction -- entities and events (plus memberships: clubs, gyms, accounts the recipient belongs to) from email bodies in one call per email. Slowest, most flexible. Also reads email signatures (extract-signatures), and on request writes a 2-4 sentence summary of a file (documents, emails, images as the model sees them, tables, code), searchable like any text and shared by identical files.",
    tech: "OpenAI-compatible LLM + prompt packs",
    commands: ["extract-llm", "extract-entities --extractor llm", "extract-events --llm", "summarize"],
  },
  {
    name: "extract-signatures",
    role: "AI/ML",
    description:
      "Who each sender works for, in which unit, and how to reach them. Rules pick the few sign-offs worth reading (about 5% of a mailbox); the local LLM then copies out company → unit, title, phone, email, website and address, and every value is checked against the text. Review on the Entities page's Email signatures tab.",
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
