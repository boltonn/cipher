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
  /** What it adds for the ones that run after it when both are chosen. */
  addsForLater?: string;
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
    note: "Also opens single compressed files, such as report.csv.gz. Archives that need a password are marked as encrypted.",
    service: "pyarchive",
    schema: "File",
  },
  textExtraction: {
    label: "Text extraction",
    Icon: FileText,
    description: "Reads the text of emails and documents.",
    note: "Also saves the files attached to emails, so that every other analytic can read those too. Scanned pages hold no text to take; OCR reads those.",
    addsForLater: "it saves the files attached to emails, so those are read as well.",
    service: "pyxberg",
    schema: "FileText",
  },
  ocr: {
    label: "OCR",
    Icon: ScanText,
    description: "Reads the text in scans and photos.",
    note: "Reads PDF pages that are only a picture, and images that look like they show text. Pages that already hold text are skipped.",
    addsForLater: "it adds the text in scans and photos, so that is read as well.",
    service: "pyocr",
    schema: "PageBlock",
  },
  textEmbedding: {
    label: "Text embedding",
    Icon: Binary,
    description: "Lets you search text by meaning.",
    note: "Finds passages about what you ask, even when they use other words. Chat uses it to answer questions.",
    service: "clir",
  },
  languageDetection: {
    label: "Language detection",
    Icon: Languages,
    description: "Tells which language each text is in.",
    note: "Lets you filter search by language, and marks results that aren't in English. Translating every file in advance needs it; translating one as you read doesn't.",
    neededFor: "splits text into the passages it labels",
    service: "detect-language",
  },
  tableExtraction: {
    label: "Table extraction",
    Icon: Table2,
    description: "Suggests what the columns of a table hold.",
    note: "Reads spreadsheets, CSV, Parquet and JSON files. From the column names and the values below them it works out, for example, that mob_no holds phone numbers.",
    service: "pytabular",
    schema: "FileTables",
  },
  entityExtraction: {
    label: "Entity extraction",
    Icon: Network,
    description: "Finds names of people, organizations and places.",
    note: "Afterwards, the names that belong to the same person, organization or place are joined. The usual engine, NERD, finds names only. GLiNER, in the settings, also finds how they are connected when the text says so.",
    addsForLater: "it finds the organization names that emblems are matched to.",
    service: "nerd",
    schema: "Mention",
  },
  contactExtraction: {
    label: "Contact extraction",
    Icon: Contact,
    description: "Reads saved contact cards.",
    note: "Takes names, email addresses and phone numbers from contact cards (.vcf), as saved by phones and mail programs.",
    service: "pyparse",
    schema: "Entity",
  },
  selectorExtraction: {
    label: "Selector extraction",
    Icon: KeyRound,
    description: "Finds email addresses, phone numbers and accounts.",
    note: "Also IP addresses, bank accounts, usernames and other identifiers, both in text and in the headers of emails.",
    service: "pyselectors",
    schema: "Mention",
  },
  relationshipExtraction: {
    label: "Email relationships",
    Icon: Waypoints,
    description: "Shows who emailed whom.",
    note: "Links the sender's address to each recipient's, and finds mailing lists and who posts to them. It covers emails only. Other connections come from Entity extraction (with GLiNER), email signatures, contact cards, tables, and faces in the same photo.",
    neededFor: "finds the email addresses it connects",
    schema: "EntityRelationship",
  },
  signatureExtraction: {
    label: "Email signature extraction",
    Icon: Signature,
    description: "Reads the contact details at the end of emails.",
    note: "Takes the name, title, employer and phone number people sign their emails with. It doesn't read handwritten signatures.",
    service: "extract-signatures",
    schema: "EmailSignature",
  },
  eventExtraction: {
    label: "Event extraction",
    Icon: CalendarClock,
    description: "Finds events in calendar files and emails.",
    note: "Normally only calendar files (.ics) are read. To find meetings and trips in the text of emails too, turn that on in the settings; it takes much longer.",
    service: "pyprompt",
    schema: "Event",
  },
  imageExtraction: {
    label: "Images in documents",
    Icon: Images,
    description: "Takes the pictures out of documents.",
    note: "From PDF, Word, PowerPoint, Excel and OpenDocument files. The image analytics then go through those pictures too. Full-page scans and tiny images are left out.",
    addsForLater: "it saves the images inside documents, so those are read as well.",
    service: "pyparse",
    schema: "Image",
  },
  imageEmbedding: {
    label: "Image embedding",
    Icon: ImageIcon,
    description: "Lets you search images by describing them.",
    note: "Also finds images that look alike, and tells other analytics which ones seem to show text, an identity document or an emblem.",
    addsForLater: "it scores which images show text, and only those are read.",
    service: "setfitcv",
  },
  identityDocument: {
    label: "Identity documents",
    Icon: IdCard,
    description: "Reads passports, licenses and identity cards.",
    note: "Takes the name, dates and number, and suggests whose it is. Only files that look like an identity document are read. With OCR, those inside scanned PDFs are found too.",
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
    note: "Goes by the name written in it, or by how much it looks like an emblem that already has an owner. Suggestions wait for your review.",
    neededFor: "finds the emblems",
    service: "find-emblems",
    schema: "EmblemSuggestion",
  },
  exifLocation: {
    label: "Photo locations",
    Icon: MapPin,
    description: "Puts photos on the map.",
    note: "Uses the location a phone or camera saved inside the photo. Many photos have none, and those are skipped.",
    service: "setfitcv",
    schema: "Location",
  },
  faceDetection: {
    label: "Face detection",
    Icon: ScanFace,
    description: "Finds the faces in images.",
    note: "You can then name each face, search for it and compare it with others.",
    service: "face",
    schema: "Face",
  },
  faceMatching: {
    label: "Face matching",
    Icon: Users,
    description: "Suggests who each face is.",
    note: "Compares each face with the people already known: named by you, or grouped in an earlier run. Suggestions wait for your review.",
    neededFor: "finds the faces",
    service: "face",
    schema: "FaceMatch",
  },
  faceClustering: {
    label: "Face clustering",
    Icon: UsersRound,
    description: "Groups faces of the same person.",
    note: "For people nobody has named yet, so that you can name all their photos at once. Very small groups are left out.",
    neededFor: "finds the faces",
    service: "face",
    schema: "Person",
  },
  plateDetection: {
    label: "License plates",
    Icon: RectangleEllipsis,
    description: "Reads license plates in photos.",
    note: "Plates it is sure of are saved. The others wait for your review.",
    service: "pyalpr",
    schema: "Mention",
  },
  textSummarization: {
    label: "Summaries",
    Icon: Sparkles,
    description: "Writes a short summary of every file.",
    note: "You don't need it to summarize one file: open the file and ask. The language model has to read each file, so doing all of them is slow.",
    isOnDemand: true,
    service: "pyprompt",
    schema: "FileSummary",
  },
  translation: {
    label: "Translation",
    Icon: Languages,
    description: "Translates every file into English.",
    note: "You don't need it to read a file in another language: search results and files are translated when you ask. Nothing is translated twice.",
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
  emblem: ["emblem", "emblems"],
};

/** What an analytic counts its work in, for this many: `page`, `pages`. */
export function unitNoun(unit: string, count: number): string {
  const [one, many] = UNIT_NOUNS[unit] ?? ["file", "files"];
  return count === 1 ? one : many;
}
