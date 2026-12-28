import type { EnrichmentProgress } from "@/features/datasets/types";
import { humanize } from "@/lib/utils";
import type { IconComponent } from "@/types/common";
import {
  Binary,
  CalendarClock,
  Contact,
  FileArchive,
  FileText,
  Gauge,
  IdCard,
  Image as ImageIcon,
  Images,
  KeyRound,
  Languages,
  MapPin,
  Network,
  RectangleEllipsis,
  ScanFace,
  ScanText,
  Shield,
  ShieldCheck,
  Signature,
  Sparkles,
  Table2,
  Users,
  UsersRound,
  Waypoints,
} from "lucide-react";

interface AnalyticMeta {
  label: string;
  Icon: IconComponent;
  /** What it does, short enough for one line in a list. */
  description: string;
  /** What else to know before running it. */
  note?: string;
  /** Why it can't run without the one it needs, to follow that one's name. */
  neededFor?: string;
  /** Done for one file at a time when someone asks while reading, so left out of a normal run. */
  isOnDemand?: boolean;
  /** The service that does it, by its name on the documentation's Analytics page. */
  service?: string;
  /** What it saves, by its name on the documentation's Schemas page. */
  schema?: string;
}

const META: Record<string, AnalyticMeta> = {
  archiveExtraction: {
    label: "Archive extraction",
    Icon: FileArchive,
    description: "Unpacks zip, 7z, rar and other archives.",
    note: "Compressed files such as report.csv.gz too. Encrypted archives are flagged.",
    service: "pyarchive",
    schema: "File",
  },
  textExtraction: {
    label: "Text extraction",
    Icon: FileText,
    description: "Reads the text of emails and documents.",
    note: "Scanned pages are left to OCR.",
    service: "pyxberg",
    schema: "FileText",
  },
  ocr: {
    label: "OCR",
    Icon: ScanText,
    description: "Reads the text in scans and photos.",
    note: "Pages that already hold text are skipped. Of the images, only those that look like they contain text are read.",
    service: "pyocr",
    schema: "PageBlock",
  },
  textEmbedding: {
    label: "Text embedding",
    Icon: Binary,
    description: "Search text by meaning, not just words.",
    note: "Finds passages about what you ask, even when they use other words. Questions in Chat use it too.",
    service: "clir",
  },
  languageDetection: {
    label: "Language detection",
    Icon: Languages,
    description: "Lets you filter search by language.",
    note: "Also marks the results that aren't in English. Translating every file in advance needs it too; translating one as you read doesn't.",
    neededFor: "splits text into the passages it labels",
    service: "detect-language",
  },
  tableExtraction: {
    label: "Table extraction",
    Icon: Table2,
    description: "Suggests what spreadsheet columns hold.",
    note: "Nothing is taken from a spreadsheet until you confirm its columns on the Tables page.",
    service: "pytabular",
    schema: "FileTables",
  },
  entityExtraction: {
    label: "Entity extraction",
    Icon: Network,
    description: "Finds the people, organizations and places.",
    note: "NERD, its default engine, finds the names. GLiNER, in its settings, also finds how they are connected when the text says so.",
    service: "nerd",
    schema: "Mention",
  },
  contactExtraction: {
    label: "Contact extraction",
    Icon: Contact,
    description: "Reads saved contact cards.",
    note: "Turns contact cards (.vcf), as saved by phones and mail programs, into names, emails and numbers.",
    service: "pyparse",
    schema: "Entity",
  },
  selectorExtraction: {
    label: "Selector extraction",
    Icon: KeyRound,
    description: "Finds emails, phone numbers and accounts.",
    note: "Also IP addresses, bank accounts, usernames and other identifiers, in text and in email headers.",
    service: "pyselectors",
    schema: "Mention",
  },
  relationshipExtraction: {
    label: "Email relationships",
    Icon: Waypoints,
    description: "Links addresses by who emailed whom.",
    note: "Also finds mailing lists and who posts to them. It covers emails only: other relationships come from Entity extraction (with GLiNER), email signatures, contact cards, tables, and faces in the same photo.",
    neededFor: "finds the email addresses it connects",
    schema: "EntityRelationship",
  },
  signatureExtraction: {
    label: "Email signature extraction",
    Icon: Signature,
    description: "Reads names and titles from email sign-offs.",
    note: "Name, title, employer and phone from the lines that end an email. Not handwritten signatures.",
    service: "extract-signatures",
    schema: "EmailSignature",
  },
  eventExtraction: {
    label: "Event extraction",
    Icon: CalendarClock,
    description: "Finds meetings in calendar files and emails.",
    note: "Calendar files are read as they are. Emails are only read when you turn that on in its settings.",
    service: "pyprompt",
    schema: "Event",
  },
  imageExtraction: {
    label: "Images in documents",
    Icon: Images,
    description: "Pulls out the pictures inside documents.",
    note: "From PDF, Word, PowerPoint, Excel and OpenDocument files, so they can be searched like any other image. Full-page scans and tiny images are left out.",
    service: "pyparse",
    schema: "Image",
  },
  imageEmbedding: {
    label: "Image embedding",
    Icon: ImageIcon,
    description: "Search images by describing them.",
    note: "Also finds similar images, and tells other analytics which ones show text, an ID or an emblem.",
    service: "setfitcv",
  },
  identityDocument: {
    label: "Identity documents",
    Icon: IdCard,
    description: "Reads passports, licenses and ID cards.",
    note: "Takes the name, dates and number, and suggests whose it is. Only files that look like one are read. With OCR, the ones inside scanned PDFs are found too.",
    neededFor: "picks out the images that look like one",
    service: "pyiddoc",
    schema: "IdentityDocumentFields",
  },
  emblemDetection: {
    label: "Emblems",
    Icon: Shield,
    description: "Finds logos, crests, badges and flags.",
    note: "Also reads any name written in them.",
    neededFor: "picks out the images likely to show one",
    service: "find-emblems",
    schema: "Emblem",
  },
  emblemMatching: {
    label: "Emblem owners",
    Icon: ShieldCheck,
    description: "Suggests whose emblem it is.",
    note: "By the name read in it, or by looking like an emblem that already has an owner. Suggestions wait for your review.",
    neededFor: "finds the emblems",
    service: "find-emblems",
    schema: "EmblemSuggestion",
  },
  exifLocation: {
    label: "Photo locations",
    Icon: MapPin,
    description: "Puts photos on the map.",
    note: "Uses the location a phone or camera saved inside the photo. Photos without one are skipped.",
    service: "setfitcv",
    schema: "Location",
  },
  faceDetection: {
    label: "Face detection",
    Icon: ScanFace,
    description: "Finds the faces in images.",
    note: "Every face found can then be named, searched for and compared with others.",
    service: "face",
    schema: "Face",
  },
  faceMatching: {
    label: "Face matching",
    Icon: Users,
    description: "Suggests who each face is.",
    note: "Compares each face with the people you have already named. Suggestions wait for your review.",
    neededFor: "finds the faces",
    service: "face",
    schema: "FaceMatch",
  },
  faceClustering: {
    label: "Face clustering",
    Icon: UsersRound,
    description: "Groups faces of the same person.",
    note: "For people nobody has named yet, so you can name all their photos at once. Very small groups are left out.",
    neededFor: "finds the faces",
    service: "face",
    schema: "Person",
  },
  plateDetection: {
    label: "License plates",
    Icon: RectangleEllipsis,
    description: "Reads license plates in photos.",
    note: "Plates read with confidence are saved. The others wait for your review.",
    service: "pyalpr",
    schema: "Mention",
  },
  textSummarization: {
    label: "Summaries",
    Icon: Sparkles,
    description: "Writes a short summary of every file.",
    note: "Not needed to summarize one file: open it and ask. The language model reads each file, so doing all of them is slow.",
    isOnDemand: true,
    service: "pyprompt",
    schema: "FileSummary",
  },
  translation: {
    label: "Translation",
    Icon: Languages,
    description: "Translates every file into English.",
    note: "Not needed to read a file in another language: search results and files are translated when you ask, and nothing is translated twice.",
    neededFor: "finds the passages that aren't in English",
    isOnDemand: true,
    service: "translate",
    schema: "FileTranslation",
  },
};

export const metaFor = (enrichmentType: string): Omit<AnalyticMeta, "description"> & { description?: string } =>
  META[enrichmentType] ?? { label: humanize(enrichmentType), Icon: Gauge };

export type StepState = "done" | "failed" | "running" | "waiting" | "not_run";

export function deriveState(progress: EnrichmentProgress | undefined): StepState {
  if (!progress) return "not_run";
  if (progress.isRunning) return "running";
  // Queued rows with no worker on them: an interrupted or stopped run, not progress.
  const outstanding = (progress.counts.pending ?? 0) + (progress.counts.processing ?? 0);
  if (outstanding > 0) return "waiting";
  // A step only reads as "failed" when nothing got through; a handful of bad
  // rows among many good ones is still done, surfaced via the failed count.
  if ((progress.counts.failed ?? 0) > 0 && progress.completed === 0) return "failed";
  return "done";
}

export const STATE_TEXT: Record<StepState, string> = {
  done: "Done",
  running: "Running",
  failed: "Failed",
  waiting: "Stopped with work waiting",
  not_run: "Not run",
};

const UNIT_NOUNS: Record<string, readonly [string, string]> = {
  image: ["image", "images"],
  page: ["page", "pages"],
  tableRow: ["row", "rows"],
  face: ["face", "faces"],
};

/** What an analytic counts its work in, for this many: `page`, `pages`. */
export function unitNoun(unit: string, count: number): string {
  const [one, many] = UNIT_NOUNS[unit] ?? ["file", "files"];
  return count === 1 ? one : many;
}
