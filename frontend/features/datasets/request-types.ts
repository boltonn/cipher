import { z } from "zod";
import { humanize } from "@/lib/utils";

/** Analytics that can be requested against a dataset. Mirrors the backend `EnrichmentType`. */
export const ENRICHMENT_TYPES = [
  "archiveExtraction",
  "textExtraction",
  "imageExtraction",
  "ocr",
  "textEmbedding",
  "imageEmbedding",
  "exifLocation",
  "faceDetection",
  "faceMatching",
  "faceClustering",
  "plateDetection",
  "identityDocument",
  "emblemDetection",
  "emblemMatching",
  "contactExtraction",
  "selectorExtraction",
  "entityExtraction",
  "relationshipExtraction",
  "eventExtraction",
  "signatureExtraction",
  "tableExtraction",
  "textSummarization",
  "languageDetection",
  "translation",
] as const;

export type EnrichmentType = (typeof ENRICHMENT_TYPES)[number];

export type AnalyticParamKind = "number" | "select" | "text" | "groups" | "filetypes" | "boolean";

/** Filetype groups a text analytic can read. Spreadsheets (`table`) are off by default: they're mapped column by column. */
export const TEXT_GROUP_OPTIONS = ["document", "email", "image", "table", "text", "code"] as const;

export interface AnalyticParamDef {
  /** camelCase key, matches the backend parameter alias. */
  key: string;
  label: string;
  kind: AnalyticParamKind;
  defaultValue: number | string | boolean;
  min?: number;
  max?: number;
  step?: number;
  options?: readonly string[];
  /** Display names for `options`, when a value isn't readable as is. */
  optionLabels?: Readonly<Record<string, string>>;
  optional?: boolean;
  /** Plain-language explanation shown behind an info icon next to the label. */
  info?: string;
  /** Example shown in an empty text field. */
  placeholder?: string;
  /** `groups` only: send the picks as one comma-joined string (the CLI takes a comma list). */
  csv?: boolean;
  /** Which emitted enrichment this param belongs to. Defaults to the def's `type`. */
  owner?: EnrichmentType;
  /** Changes how the work is split up more than what is found: left out of the guided start. */
  isTuning?: boolean;
  /** What an empty optional number means, e.g. "Every page". */
  emptyLabel?: string;
  /** Another switch of the same analytic: this one changes nothing while it is off. */
  onlyWith?: string;
}

export interface AnalyticDef {
  /** UI identity + the default emitted enrichment type. */
  type: EnrichmentType;
  label: string;
  params: readonly AnalyticParamDef[];
  /**
   * Enrichment payload entries this one toggle expands to on submit. Defaults
   * to `[type]`; a composite like "Face recognition" emits several.
   */
  emits?: readonly EnrichmentType[];
  /**
   * Analytics that must run first for this one to produce anything. Mirrors the
   * backend `ENRICHMENT_DEPENDENCIES` (source of truth; also at
   * `GET /enrichments/config`). Enabling this analytic auto-enables these.
   */
  dependsOn?: readonly EnrichmentType[];
}

/**
 * Form metadata for each analytic. Every param is a `cipher <command>` option with
 * the CLI's own default -- mirrors `cipher.schemas.dataset_request` (held to the
 * CLI by `test_request_params.py`).
 */
const minImageSide = (owner?: EnrichmentType): AnalyticParamDef => ({
  key: "minImageSide",
  label: "Smallest image (px)",
  info: "Images with a side shorter than this many pixels are skipped, such as icons and invisible tracking images. They stay in the dataset.",
  kind: "number",
  min: 1,
  step: 1,
  defaultValue: 64,
  owner,
});

const llmConcurrency: AnalyticParamDef = {
  key: "concurrency",
  label: "LLM concurrency",
  info: "How many files are sent to the LLM at the same time. Higher is faster if the model server has room; the local model runs 16 at once, so 16 keeps it busy.",
  kind: "number",
  min: 1,
  max: 64,
  step: 1,
  defaultValue: 16,
  isTuning: true,
};

/** Single filetypes in or out on top of the groups (`--filetype` / `--exclude-filetype`); names as the filetyper gives them. */
const FILETYPE_PARAMS: AnalyticParamDef[] = [
  {
    key: "filetypes",
    label: "Also read filetypes",
    kind: "filetypes",
    optional: true,
    placeholder: "e.g. markdown, txtutf8",
    info: "Single filetypes from groups that aren't selected, comma-separated, e.g. markdown from the text group. A filetype whose group is already selected is refused.",
    defaultValue: "",
  },
  {
    key: "excludeFiletypes",
    label: "Skip filetypes",
    kind: "filetypes",
    optional: true,
    placeholder: "e.g. json",
    info: "Filetypes to leave out of the selected groups, comma-separated, e.g. json from the document group. A filetype whose group isn't selected is refused.",
    defaultValue: "",
  },
];

/** For an analytic that reads only certain files: which of those (`--filetype`). */
const onlyFiletypes = (owner?: EnrichmentType): AnalyticParamDef => ({
  key: "filetypes",
  label: "Only filetypes",
  kind: "filetypes",
  optional: true,
  placeholder: "e.g. pdf, png",
  info: "Read only these filetypes, comma-separated. Blank reads every one this analytic can. One it can't read is refused.",
  defaultValue: "",
  owner,
});

const textGroups = (defaultValue: string): AnalyticParamDef => ({
  key: "filetypeGroups",
  label: "Filetype groups",
  kind: "groups",
  options: [...TEXT_GROUP_OPTIONS],
  defaultValue,
  info: "Which kinds of file to read. Images have text only after OCR. Spreadsheets are better left to Table extraction. For plain text and code, add them to Text extraction's kinds too.",
});

export const ANALYTICS: readonly AnalyticDef[] = [
  {
    type: "archiveExtraction",
    label: "Archive extraction",
    params: [
      {
        key: "maxDepth",
        label: "Nesting depth",
        kind: "number",
        min: 0,
        max: 32,
        step: 1,
        info: "How many archives-inside-archives levels to open. Deeper ones are listed as skipped.",
        defaultValue: 5,
      },
      {
        key: "maxArchiveGib",
        label: "Largest archive to open (GiB)",
        kind: "number",
        min: 1,
        step: 1,
        optional: true,
        info: "Archives bigger than this are skipped. Empty: no limit for local files, 50 GiB for S3 (7z, rar and iso are copied locally before 7-Zip reads them).",
        defaultValue: "",
      },
      {
        key: "maxTotalGib",
        label: "Max per archive (GiB)",
        kind: "number",
        min: 1,
        step: 1,
        info: "Stop an archive that has written this much. Guards against zip bombs and full disks.",
        defaultValue: 20,
      },
      {
        key: "maxMemberGib",
        label: "Max per file (GiB)",
        kind: "number",
        min: 1,
        step: 1,
        info: "Stop an archive when one file inside it grows past this.",
        defaultValue: 8,
      },
      {
        key: "maxRatio",
        label: "Max compression ratio",
        kind: "number",
        min: 2,
        step: 10,
        info: "Stop a file that expands more than this many times its compressed size (past 64 MiB). Real files rarely pass 100; zip bombs reach millions.",
        defaultValue: 250,
      },
      {
        key: "maxEntries",
        label: "Max files per archive",
        kind: "number",
        min: 1,
        step: 1000,
        info: "Refuse an archive that lists more files than this.",
        defaultValue: 1000000,
      },
      {
        key: "minFreeGib",
        label: "Disk to keep free (GiB)",
        kind: "number",
        min: 0,
        step: 1,
        info: "Stop unpacking when the scratch disk has less free space than this.",
        defaultValue: 10,
      },
      {
        key: "sandbox",
        label: "7-Zip sandbox",
        kind: "select",
        options: ["bestEffort", "required", "off"],
        optionLabels: {
          bestEffort: "Best effort",
          required: "Required",
          off: "Off",
        },
        info: "7z, rar and iso are read by 7-Zip in a sandbox (no network, only the archive visible). Best effort uses what this machine allows; Required fails those archives where part of it can't apply; Off runs 7-Zip unconfined, for machines where the sandbox gets in its way (size limits still hold).",
        defaultValue: "bestEffort",
      },
    ],
  },
  {
    type: "textExtraction",
    label: "Text extraction",
    dependsOn: ["archiveExtraction"],
    params: [
      {
        key: "chunker",
        label: "How text is cut up",
        kind: "select",
        options: ["clir", "kreuzberg"],
        info: "How text is cut into passages for search: clir cuts at the length the search model reads best, kreuzberg follows the document's own headings and paragraphs.",
        defaultValue: "clir",
      },
      {
        key: "chunkSize",
        label: "Passage length (tokens)",
        kind: "number",
        min: 64,
        max: 4096,
        step: 32,
        info: "How long each passage is; a token is about three quarters of a word. Text embedding has to use the same number.",
        defaultValue: 256,
      },
      {
        key: "ocrBackend",
        label: "Read scans while extracting",
        kind: "select",
        options: ["none", "easyocr", "tesseract"],
        info: "Reads scanned PDF pages right away with a simpler engine. Leave it at none when you also run OCR, which reads them better.",
        defaultValue: "none",
      },
      {
        // Images get their text from OCR, so they aren't a choice here.
        key: "filetypeGroups",
        label: "Filetype groups",
        kind: "groups",
        options: ["document", "email", "table", "text", "code"],
        info: "Which kinds of file to take text from. Add tables, text or code to search inside spreadsheets, plain text files or source code. Images get their text from OCR.",
        defaultValue: "document,email",
      },
      ...FILETYPE_PARAMS,
      {
        key: "archives",
        label: "Unpack archives too",
        kind: "boolean",
        info: "Also opens the archives attached to emails, and any emails and archives inside those.",
        defaultValue: true,
      },
      {
        key: "inlineImages",
        label: "Save images shown in email bodies",
        kind: "boolean",
        info: "Saves the pictures an email shows in its text, such as logos and pasted screenshots, as files of their own. They aren't listed as attachments.",
        defaultValue: true,
      },
    ],
  },
  {
    type: "ocr",
    label: "OCR",
    dependsOn: ["textExtraction"],
    params: [
      {
        key: "clipThreshold",
        label: "How sure an image has text",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        info: "Image embedding gives each image a score for how much it looks like a screenshot, scan, receipt or sign. OCR reads the ones at or above this: lower reads more images, higher fewer.",
        defaultValue: 0.5,
      },
      {
        key: "minChars",
        label: "Characters that make a page readable",
        kind: "number",
        min: 0,
        step: 1,
        info: "A PDF page with fewer characters of text than this is taken for a scan, and OCR reads it. Pages with more are left alone.",
        defaultValue: 20,
      },
      {
        key: "allImages",
        label: "Read every image",
        kind: "boolean",
        info: "Reads all images, photos included, without checking first whether they show text. Much slower. Use it when images with text were missed.",
        defaultValue: false,
      },
      {
        key: "force",
        label: "Read every PDF page",
        kind: "boolean",
        info: "Also reads pages that already have text, for when that text is garbled.",
        defaultValue: false,
      },
      minImageSide(),
      onlyFiletypes(),
    ],
  },
  {
    type: "textEmbedding",
    label: "Text embedding",
    dependsOn: ["textExtraction"],
    params: [
      {
        key: "chunkSize",
        label: "Chunk size (tokens)",
        kind: "number",
        min: 64,
        max: 4096,
        step: 32,
        info: "Passage length in tokens (roughly 3/4 of a word each). Keep equal to Text extraction's chunk size.",
        defaultValue: 256,
        isTuning: true,
      },
      {
        key: "chunkOverlap",
        label: "Chunk overlap (tokens)",
        kind: "number",
        min: 0,
        max: 1024,
        step: 1,
        info: "Tokens repeated between neighbouring passages so a sentence split across a boundary is still found.",
        defaultValue: 0,
        isTuning: true,
      },
      {
        key: "maxPages",
        label: "Pages per document",
        kind: "number",
        min: 1,
        step: 1,
        defaultValue: "",
        info: "Reads only the first pages of each document, so that very long ones don't fill the search results.",
        optional: true,
        emptyLabel: "Every page",
      },
      textGroups("document,email,image"),
      ...FILETYPE_PARAMS,
    ],
  },
  {
    type: "imageExtraction",
    label: "Images in documents",
    dependsOn: ["textExtraction"],
    params: [onlyFiletypes()],
  },
  {
    type: "imageEmbedding",
    label: "Image embedding",
    dependsOn: ["archiveExtraction"],
    params: [
      minImageSide(),
      onlyFiletypes(),
      {
        key: "classify",
        label: "Score with tag heads",
        kind: "boolean",
        info: "While embedding, also predict image tags with the tag classifiers trained on your labels (Admin > Tag training).",
        defaultValue: false,
        isTuning: true,
      },
    ],
  },
  {
    type: "exifLocation",
    label: "Photo locations",
    dependsOn: ["archiveExtraction"],
    params: [onlyFiletypes()],
  },
  {
    type: "faceDetection",
    label: "Face recognition",
    dependsOn: ["archiveExtraction"],
    emits: ["faceDetection", "faceMatching"],
    params: [
      minImageSide("faceDetection"),
      onlyFiletypes("faceDetection"),
      {
        key: "similarity",
        label: "How alike two faces must look",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        defaultValue: 0.61,
        info: "A face at least this much like a known person's is suggested as theirs, for you to confirm. Lower suggests more, and more of them wrong.",
        owner: "faceMatching",
      },
      {
        key: "perFaceLimit",
        label: "Candidates per reference face",
        kind: "number",
        min: 1,
        step: 1,
        defaultValue: 500,
        info: "For each person's reference faces, how many of the most similar unassigned faces are checked against the threshold.",
        owner: "faceMatching",
        isTuning: true,
      },
      {
        key: "verifiedOnly",
        label: "Verified people only",
        kind: "boolean",
        defaultValue: false,
        info: "Suggests only people someone has verified, not the unnamed ones Face clustering made.",
        owner: "faceMatching",
      },
    ],
  },
  {
    type: "plateDetection",
    label: "License plates",
    dependsOn: ["archiveExtraction"],
    params: [minImageSide("plateDetection"), onlyFiletypes()],
  },
  {
    type: "identityDocument",
    label: "Identity documents",
    dependsOn: ["imageEmbedding"],
    params: [
      {
        key: "clipThreshold",
        label: "How sure an image shows an identity document",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        defaultValue: 0.5,
        info: "Image embedding gives each image a score for how much it looks like an identity document; the ones at or above this are read. So is any file whose text reads like one, whatever its score.",
      },
      {
        key: "maxPages",
        label: "Pages per PDF",
        kind: "number",
        min: 1,
        step: 1,
        defaultValue: 10,
        info: "Reads only the first pages of each PDF that looks like it holds an identity document.",
      },
      onlyFiletypes(),
      { ...llmConcurrency, defaultValue: 4 },
    ],
  },
  {
    type: "emblemDetection",
    label: "Emblems",
    dependsOn: ["imageEmbedding"],
    params: [
      {
        key: "threshold",
        label: "How sure an image shows an emblem",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        defaultValue: 0.5,
        info: "Image embedding gives each image a score for how much it looks like an emblem. Lower finds more, and more that aren't one.",
      },
      {
        key: "read",
        label: "Read names in emblems",
        kind: "boolean",
        defaultValue: true,
        info: "Reads the name written in each emblem, so that the organization with that name can be suggested as its owner.",
      },
      onlyFiletypes(),
    ],
  },
  {
    type: "emblemMatching",
    label: "Emblem owners",
    dependsOn: ["emblemDetection"],
    params: [
      {
        key: "minSimilarity",
        label: "How alike two emblems must look",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        defaultValue: 0.9,
        info: "An emblem at least this much like one an organization already has is suggested as theirs.",
      },
      {
        key: "maxHashDistance",
        label: "Look-alike distance",
        kind: "number",
        min: 0,
        max: 16,
        step: 1,
        defaultValue: 4,
        info: "How many of 64 picture-fingerprint bits two emblems may differ by and still count as the same mark. 0 = identical copies only.",
        isTuning: true,
      },
    ],
  },
  {
    type: "faceClustering",
    label: "Face clustering",
    dependsOn: ["faceDetection"],
    params: [
      {
        key: "similarity",
        label: "How alike two faces must look",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        info: "Faces at least this much alike are grouped as one person. Lower makes bigger groups, which may mix people up.",
        defaultValue: 0.61,
      },
      {
        key: "minImages",
        label: "Images needed per person",
        kind: "number",
        min: 1,
        max: 1000,
        step: 1,
        info: "A group becomes a person only if its faces come from at least this many different images.",
        defaultValue: 3,
      },
      {
        key: "minFaces",
        label: "Faces needed per person",
        kind: "number",
        min: 2,
        max: 1000,
        step: 1,
        info: "A group becomes a person only if it holds at least this many faces.",
        defaultValue: 2,
      },
      {
        key: "k",
        label: "Neighbours per face",
        kind: "number",
        min: 2,
        max: 200,
        step: 1,
        info: "How many nearest faces each face is compared with when building clusters. Higher finds more links but is slower.",
        defaultValue: 20,
        isTuning: true,
      },
      {
        key: "noMerge",
        label: "Always make new people",
        kind: "boolean",
        info: "Make a new person for every group, instead of adding it to a similar one found in an earlier run.",
        defaultValue: false,
      },
    ],
  },
  {
    type: "contactExtraction",
    label: "Contact extraction",
    dependsOn: ["archiveExtraction"],
    params: [],
  },
  {
    type: "selectorExtraction",
    label: "Selector extraction",
    dependsOn: ["textExtraction"],
    params: [textGroups("document,email,image"), ...FILETYPE_PARAMS],
  },
  {
    type: "entityExtraction",
    label: "Entity extraction",
    dependsOn: ["textExtraction"],
    params: [
      {
        key: "extractor",
        label: "Engine",
        kind: "select",
        options: ["nerd", "gliner", "llm"],
        optionLabels: { nerd: "NERD, fastest", gliner: "GLiNER, also relations", llm: "Local LLM, slowest" },
        info: "NERD finds names only. GLiNER also finds how they relate to each other. The local LLM is the most accurate and by far the slowest.",
        defaultValue: "nerd",
      },
      {
        key: "threshold",
        label: "How sure a name must be",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        defaultValue: "",
        info: "Names the engine is less sure of are dropped: higher gives fewer but more reliable names. Blank uses the engine's own (NERD 50%, GLiNER 65%); the local LLM ignores it.",
        optional: true,
        emptyLabel: "Engine's own",
      },
      textGroups("document,email,image"),
      ...FILETYPE_PARAMS,
    ],
  },
  {
    type: "relationshipExtraction",
    label: "Relationship extraction",
    dependsOn: ["selectorExtraction"],
    params: [],
  },
  {
    type: "eventExtraction",
    label: "Event extraction",
    params: [
      {
        key: "llm",
        label: "Find events in email text",
        kind: "boolean",
        info: "Off: only calendar files (.ics) become events. On: the language model also reads emails for meetings, bookings, trips and memberships, which takes much longer.",
        defaultValue: false,
      },
      {
        key: "docs",
        label: "Include documents",
        kind: "boolean",
        info: "Also reads documents such as PDF and Word files. Needs the setting above to be on.",
        defaultValue: false,
        onlyWith: "llm",
      },
      {
        key: "travelOnly",
        label: "Travel only",
        kind: "boolean",
        info: "Looks only for trips and stays: flights, trains, rental cars and hotels. Much quicker on mail that is full of meetings. Files it reads are tagged travel instead of event.",
        defaultValue: false,
        onlyWith: "llm",
      },
      {
        key: "gate",
        label: "Pre-filter with GLiNER",
        kind: "boolean",
        info: "Before the slow LLM read, a fast GLiNER model scores each email and only likely events go on. Spam and promotions are skipped either way.",
        defaultValue: true,
        isTuning: true,
      },
      {
        key: "gateThreshold",
        label: "Pre-filter threshold",
        kind: "number",
        min: 0,
        max: 1,
        step: 0.01,
        info: "GLiNER scores each email 0-1 for 'a booking, itinerary or plan to meet' and for 'a membership', and keeps the higher (travel only: for 'a travel booking, itinerary or arrangements'). Emails at or above this go to the LLM. A small sample below it (5%) is read anyway to measure what the filter misses. Blank uses the default (0.4, travel only 0.5).",
        defaultValue: "",
        optional: true,
        isTuning: true,
      },
      llmConcurrency,
    ],
  },
  {
    type: "signatureExtraction",
    label: "Email signature extraction",
    dependsOn: ["textExtraction"],
    params: [
      {
        key: "includeBulk",
        label: "Include newsletters & notifications",
        kind: "boolean",
        info: "Mail that Gmail sorted into Promotions, Updates, Social or Forums is skipped, because it is rarely signed by a person. Turn this on to read it too.",
        defaultValue: false,
      },
      llmConcurrency,
    ],
  },
  {
    type: "tableExtraction",
    label: "Table extraction",
    dependsOn: ["archiveExtraction"],
    params: [
      {
        key: "detectors",
        label: "Column detectors",
        kind: "groups",
        csv: true,
        options: ["header", "validators", "gliner", "nerd", "llm"],
        info: "How each column's meaning is guessed. header: from the column name. validators: from values that look like emails, phones or dates. gliner / nerd / llm: a model reads sample values; slower, but catches unlabeled name or place columns.",
        defaultValue: "header,validators",
        isTuning: true,
      },
      {
        key: "region",
        label: "Country for phone numbers",
        kind: "text",
        defaultValue: "",
        placeholder: "e.g. US",
        info: "Two-letter country code, such as US or GB, for phone numbers written without + and a country code.",
        optional: true,
      },
      onlyFiletypes(),
    ],
  },
  {
    type: "textSummarization",
    label: "Summaries",
    params: [
      textGroups("document,email,image,table,code"),
      ...FILETYPE_PARAMS,
      {
        key: "language",
        label: "Language",
        kind: "text",
        info: "The language summaries are written in, whatever language the file is in.",
        defaultValue: "English",
      },
      llmConcurrency,
    ],
  },
  {
    type: "languageDetection",
    label: "Language detection",
    dependsOn: ["textEmbedding"],
    params: [textGroups("document,email,image"), ...FILETYPE_PARAMS],
  },
  {
    type: "translation",
    label: "Translation",
    dependsOn: ["languageDetection"],
    params: [
      textGroups("document,email,image"),
      ...FILETYPE_PARAMS,
      {
        key: "concurrency",
        label: "Model concurrency",
        info: "How many passages are sent to the translation model at once. 64 suits one GPU.",
        kind: "number",
        min: 1,
        max: 256,
        step: 1,
        defaultValue: 64,
        isTuning: true,
      },
    ],
  },
] as const;

const ANALYTIC_BY_TYPE: Record<string, AnalyticDef> = Object.fromEntries(ANALYTICS.map((a) => [a.type, a]));

/** The options of one pipeline step, whichever analytic lists them (face matching's are under Face recognition). */
export const paramsFor = (type: string): AnalyticParamDef[] =>
  ANALYTICS.flatMap((analytic) => analytic.params.filter((param) => (param.owner ?? analytic.type) === type));

/** An analytic's options by backend key: only the ones that differ from their defaults. */
export type ParamValues = Readonly<Record<string, unknown>>;

/** A list option's entries: the backend's comma-separated default, or what the user picked. */
export const listOf = (value: unknown): string[] =>
  Array.isArray(value) ? value : typeof value === "string" && value ? value.split(",") : [];

/** An option's default as a reader would say it: `50%`, `Off`, `Document, email and image`. */
export function defaultText({ kind, defaultValue, options, optionLabels, max, emptyLabel }: AnalyticParamDef): string {
  if (kind === "boolean") return defaultValue ? "on" : "off";
  if (kind === "groups") return listOf(defaultValue).map(humanize).join(", ").toLowerCase();
  if (defaultValue === "") return (emptyLabel ?? "not set").toLowerCase();
  if (options) return optionLabels?.[String(defaultValue)] ?? String(defaultValue);
  if (max === 1) return `${Math.round(Number(defaultValue) * 100)}%`;
  return defaultValue.toLocaleString();
}

/** Whether an analytic is set to read PDFs or images, the only files OCR adds text to. */
export function readsScans(type: string, values: ParamValues = {}): boolean {
  const param = paramsFor(type).find((it) => it.key === "filetypeGroups");
  if (!param) return type === "eventExtraction" && !!values.llm && !!values.docs;
  const groups = listOf(values.filetypeGroups ?? param.defaultValue);
  const readsPdfs = groups.includes("document") && !listOf(values.excludeFiletypes).includes("pdf");
  return readsPdfs || groups.includes("image") || listOf(values.filetypes).length > 0;
}

/** Whether an analytic has any option a user would change, besides which files it reads. */
export const hasSettings = (type: string) =>
  paramsFor(type).some((param) => !param.isTuning && param.kind !== "filetypes");

/** `type` plus every analytic it (transitively) `dependsOn`. */
export function withPrerequisites(type: EnrichmentType): EnrichmentType[] {
  const out = new Set<EnrichmentType>();
  const visit = (t: EnrichmentType) => {
    if (out.has(t)) return;
    out.add(t);
    for (const dep of ANALYTIC_BY_TYPE[t]?.dependsOn ?? []) visit(dep);
  };
  visit(type);
  return [...out];
}

/** Every analytic that (transitively) `dependsOn` `type`. */
export function dependentsOf(type: EnrichmentType): EnrichmentType[] {
  const out = new Set<EnrichmentType>();
  const visit = (t: EnrichmentType) => {
    for (const a of ANALYTICS) {
      if (!out.has(a.type) && (a.dependsOn ?? []).includes(t)) {
        out.add(a.type);
        visit(a.type);
      }
    }
  };
  visit(type);
  return [...out];
}

export const analyticLabel = (type: EnrichmentType): string => ANALYTIC_BY_TYPE[type]?.label ?? humanize(type);

const groupsSchema = z.array(z.enum(TEXT_GROUP_OPTIONS)).min(1);
const filetypesSchema = z.array(z.string().regex(/^[\w-]+$/, "Filetypes are single words, e.g. markdown")).optional();
const fileSelection = { filetypes: filetypesSchema, excludeFiletypes: filetypesSchema };
const concurrencySchema = z.number().int().min(1).max(64);
const minImageSideSchema = z.number().int().min(1);
const noParams = z.object({});

/** Per-analytic parameter validation, keyed by enrichment type. */
export const paramSchemas: Record<EnrichmentType, z.ZodType> = {
  archiveExtraction: z.object({
    maxArchiveGib: z.number().positive().optional(),
    maxDepth: z.number().int().min(0).max(32),
    maxTotalGib: z.number().positive(),
    maxMemberGib: z.number().positive(),
    maxRatio: z.number().gt(1),
    maxEntries: z.number().int().min(1),
    minFreeGib: z.number().min(0),
    sandbox: z.enum(["bestEffort", "required", "off"]),
  }),
  textExtraction: z.object({
    chunker: z.enum(["kreuzberg", "clir"]),
    chunkSize: z.number().int().min(64).max(4096),
    ocrBackend: z.enum(["none", "easyocr", "tesseract"]),
    filetypeGroups: groupsSchema,
    ...fileSelection,
    archives: z.boolean(),
    inlineImages: z.boolean(),
  }),
  imageExtraction: z.object(fileSelection),
  ocr: z.object({
    clipThreshold: z.number().min(0).max(1),
    minChars: z.number().int().min(0),
    allImages: z.boolean(),
    force: z.boolean(),
    minImageSide: minImageSideSchema,
    ...fileSelection,
  }),
  textEmbedding: z.object({
    chunkSize: z.number().int().min(64).max(4096),
    chunkOverlap: z.number().int().min(0).max(1024),
    maxPages: z.number().int().min(1).optional(),
    filetypeGroups: groupsSchema,
    ...fileSelection,
  }),
  imageEmbedding: z.object({
    minImageSide: minImageSideSchema,
    classify: z.boolean(),
    ...fileSelection,
  }),
  exifLocation: z.object(fileSelection),
  faceDetection: z.object({ minImageSide: minImageSideSchema, ...fileSelection }),
  plateDetection: z.object({ minImageSide: minImageSideSchema, ...fileSelection }),
  faceMatching: z.object({
    similarity: z.number().min(0).max(1),
    perFaceLimit: z.number().int().min(1),
    verifiedOnly: z.boolean(),
  }),
  identityDocument: z.object({
    clipThreshold: z.number().min(0).max(1),
    maxPages: z.number().int().min(1),
    concurrency: concurrencySchema,
    ...fileSelection,
  }),
  emblemDetection: z.object({ threshold: z.number().min(0).max(1), read: z.boolean(), ...fileSelection }),
  emblemMatching: z.object({
    minSimilarity: z.number().min(0).max(1),
    maxHashDistance: z.number().int().min(0).max(16),
  }),
  faceClustering: z.object({
    similarity: z.number().min(0).max(1),
    minImages: z.number().int().min(1).max(1000),
    minFaces: z.number().int().min(2).max(1000),
    k: z.number().int().min(2).max(200),
    noMerge: z.boolean(),
  }),
  contactExtraction: noParams,
  selectorExtraction: z.object({ filetypeGroups: groupsSchema, ...fileSelection }),
  entityExtraction: z.object({
    extractor: z.enum(["llm", "gliner", "nerd"]),
    threshold: z.number().min(0).max(1).optional(),
    filetypeGroups: groupsSchema,
    ...fileSelection,
  }),
  relationshipExtraction: noParams,
  eventExtraction: z.object({
    llm: z.boolean(),
    docs: z.boolean(),
    travelOnly: z.boolean(),
    gate: z.boolean(),
    gateThreshold: z.number().min(0).max(1).optional(),
    concurrency: concurrencySchema,
  }),
  signatureExtraction: z.object({
    includeBulk: z.boolean(),
    concurrency: concurrencySchema,
  }),
  tableExtraction: z.object({
    detectors: z.string().regex(/^(header|validators|gliner|nerd|llm)(,(header|validators|gliner|nerd|llm))*$/, {
      message: "Comma list of: header, validators, gliner, nerd, llm",
    }),
    region: z.string().length(2).optional(),
    ...fileSelection,
  }),
  textSummarization: z.object({
    filetypeGroups: groupsSchema,
    ...fileSelection,
    language: z.string().trim().min(1),
    concurrency: concurrencySchema,
  }),
  languageDetection: z.object({ filetypeGroups: groupsSchema, ...fileSelection }),
  translation: z.object({
    filetypeGroups: groupsSchema,
    ...fileSelection,
    concurrency: z.number().int().min(1).max(256),
  }),
};

export const datasetRequestSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  datasetId: z.string().trim().min(1, "Dataset ID is required").max(255),
  description: z.string().trim().max(5000).optional(),
  analytics: z
    .array(
      z.object({
        enrichmentType: z.enum(ENRICHMENT_TYPES),
        parameters: z.record(z.string(), z.unknown()),
      })
    )
    .min(1, "Select at least one analytic"),
});

export type DatasetRequestInput = z.infer<typeof datasetRequestSchema>;

export interface DatasetRequestResult {
  issueNumber: number;
  issueUrl: string;
  issuesUrl: string;
}

export interface DatasetRequestConfig {
  configured: boolean;
  repo?: string;
  issuesUrl?: string;
}

/* -------------------------------------------------------------------------- */
/*  Enrichment time estimates (mirrors backend `cipher.schemas.estimation`)   */
/* -------------------------------------------------------------------------- */

export type RunDevice = "cpu" | "cuda" | "mps" | "na";
/** `measured` from prior runs on this machine; `none` until an analytic has run here (nothing is guessed). */
export type EstimateConfidence = "measured" | "none";

export interface EnrichmentWorkload {
  enrichmentType: string;
  unit: string;
  unitCount: number;
  byteCount: number;
  /** Units sure to be processed, when `unitCount` is only the most it can be. */
  certainUnits: number | null;
  /** False while the work can't be counted yet; `note` says why. */
  isCounted: boolean;
  /** Units assumed while they can't be counted (`EstimateAssumptions`). */
  assumedUnits: number | null;
  /** Of `unitCount`, those that aren't there yet but assumed. */
  expectedUnits: number;
  /** False when the dataset holds nothing this could work on. */
  hasFiles: boolean;
  estimable: boolean;
  note: string | null;
}

/**
 * Mirrors backend `EnrichmentConfig`; `dependencies` maps a type to its direct hard prerequisites,
 * `runsAfter` to steps it waits for only when both are chosen (never added for it).
 */
export interface EnrichmentConfig {
  pipelineOrder: string[];
  dependencies: Record<string, string[]>;
  runsAfter: Record<string, string[]>;
  /** The files each analytic reads unless told otherwise. */
  defaultFiles: Record<string, FiletypeSelection>;
  /** Where each runs: one at a time on the processor, and one on the graphics card. */
  pools: Record<string, "cpu" | "gpu">;
  assumptions: EstimateAssumptions;
  runnable: string[];
}

/** What files are taken to hold until the analytic that finds out has run: shares (0..1), and how many in each. */
export interface EstimateAssumptions {
  emailsWithAttachments: number;
  attachmentsPerEmail: number;
  documentsWithImages: number;
  imagesPerDocument: number;
  imagesWithText: number;
  identityDocuments: number;
  imagesWithEmblem: number;
  imagesWithFaces: number;
  facesPerImage: number;
}

/** Every prerequisite of `type`, transitively, from the config's direct-dependency map. */
export function allPrerequisites(dependencies: Record<string, string[]>, type: string): string[] {
  const out = new Set<string>();
  const visit = (t: string) => {
    for (const dep of dependencies[t] ?? []) {
      if (out.has(dep)) continue;
      out.add(dep);
      visit(dep);
    }
  };
  visit(type);
  return [...out];
}

/** Which files are read: whole groups, without some filetypes, plus filetypes of other groups. */
export interface FiletypeSelection {
  filetypeGroups: string[];
  filetypes: string[];
  excludeFiletypes: string[];
}

export interface EnrichmentEstimate {
  enrichmentType: string;
  /** Device class the analytic runs on; `na` = no local model (CPU parsing or a served LLM). */
  device: RunDevice;
  eligible: EnrichmentWorkload;
  estimateSeconds: number | null;
  lowSeconds: number | null;
  highSeconds: number | null;
  /** Of these, loading its models: it takes this long however little there is to read. Known before the files are. */
  startupSeconds: number | null;
  confidence: EstimateConfidence;
  /** False when its speed comes from another computer. */
  isThisComputer: boolean;
  basis: string;
  prerequisites: string[];
  /** 0..1, share already complete. */
  progress: number;
  /** The files it reads with these options; null when nothing is left for it. */
  filetypeSelection: FiletypeSelection | null;
  /** Analytics it builds on that don't read some of the files it is set to. */
  leftOutBy: string[];
}

/** What to estimate a dataset's analytics with, where it differs from their defaults; mirrors backend `EstimateRequest`. */
export interface EstimateRequest {
  steps?: { stepType: string; parameters?: Record<string, unknown> }[];
  /** Limit every analytic to these files. */
  filetypeSelection?: FiletypeSelection | null;
  /** Analytics that aren't going to run: what they would add for the others isn't counted. */
  leftOut?: string[];
  /** The backend's own for those not given. */
  assumptions?: Partial<EstimateAssumptions>;
}

/** The dataset has something for this analytic to process. */
export const hasWork = ({ eligible }: EnrichmentEstimate) =>
  eligible.hasFiles && (!eligible.estimable || eligible.unitCount > 0);

export interface DatasetEnrichmentEstimates {
  datasetId: string;
  isStaged: boolean;
  accelerator: RunDevice;
  dateGenerated: string;
  items: EnrichmentEstimate[];
}

/** Longest first: a time is told in the first unit it holds at least 1.5 of. */
const TIME_UNITS = [
  { name: "days", seconds: 86_400 },
  { name: "hours", seconds: 3_600 },
  { name: "min", seconds: 60 },
  { name: "sec", seconds: 1 },
];

const timeUnit = (seconds: number) => TIME_UNITS.find((unit) => seconds >= unit.seconds * 1.5) ?? TIME_UNITS[3];

/** Days and hours keep a decimal below ten; nothing is timed closely enough for more. */
function inUnit(seconds: number, unit: (typeof TIME_UNITS)[number]): string {
  const amount = seconds / unit.seconds;
  return String(unit.seconds >= 3_600 && amount < 10 ? Math.round(amount * 10) / 10 : Math.round(amount));
}

/** About how long: `~45 sec`, `~12 min`, `~2.5 hours`, `~1.6 days`. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "n/a";
  const unit = timeUnit(seconds);
  return `~${inUnit(seconds, unit)} ${unit.name}`;
}

/** `2 to 6 min`; `up to 6 hours` when it may also take next to nothing; one time when both ends are about the same. */
export function formatRange(low: number, high: number): string {
  if (high <= low * 1.25 || high - low < 10) return formatDuration(high);
  const unit = timeUnit(high);
  const [from, to] = [inUnit(low, unit), inUnit(high, unit)];
  if (from === to) return formatDuration(high);
  return `${low < high * 0.2 ? "up" : from} to ${to} ${unit.name}`;
}

/** Sequential total of the timed estimates, plus how many analytics with work left have no timing yet. */
export function sumEstimates(items: EnrichmentEstimate[]): string {
  const low = items.reduce((sum, it) => sum + (it.lowSeconds ?? 0), 0);
  const high = items.reduce((sum, it) => sum + (it.highSeconds ?? 0), 0);
  const untimed = items.filter(
    (it) => it.estimateSeconds == null && it.eligible.estimable && it.eligible.unitCount > 0 && it.progress < 0.999
  ).length;
  if (!untimed) return formatRange(low, high);
  const note = `${untimed} not yet timed`;
  return high > 0 ? `${formatRange(low, high)} + ${note}` : note;
}

/* -------------------------------------------------------------------------- */
/*  Enrichment requests (mirrors backend `EnrichmentRequest`)                 */
/* -------------------------------------------------------------------------- */

export const enrichmentRequestSchema = z.object({
  datasetId: z.string().min(1),
  analytics: z
    .array(
      z.object({
        enrichmentType: z.string(),
        parameters: z.record(z.string(), z.unknown()),
      })
    )
    .min(1, "Select at least one analytic"),
  note: z.string().trim().max(5000, "Keep the note under 5000 characters").optional(),
});

export type EnrichmentRequestInput = z.infer<typeof enrichmentRequestSchema>;

export interface EnrichmentRequestResult {
  title: string;
  /** Issue markdown -- copy it into an issue when GitHub isn't configured. */
  body: string;
  issueNumber: number | null;
  issueUrl: string | null;
}
