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

const META: Record<string, { label: string; Icon: IconComponent }> = {
  archiveExtraction: { label: "Archive extraction", Icon: FileArchive },
  textExtraction: { label: "Text extraction", Icon: FileText },
  imageExtraction: { label: "Images in documents", Icon: Images },
  ocr: { label: "OCR", Icon: ScanText },
  textEmbedding: { label: "Text embedding", Icon: Binary },
  imageEmbedding: { label: "Image embedding", Icon: ImageIcon },
  exifLocation: { label: "Photo locations", Icon: MapPin },
  faceDetection: { label: "Face detection", Icon: ScanFace },
  faceMatching: { label: "Face matching", Icon: Users },
  faceClustering: { label: "Face clustering", Icon: UsersRound },
  plateDetection: { label: "License plates", Icon: RectangleEllipsis },
  identityDocument: { label: "Identity documents", Icon: IdCard },
  emblemDetection: { label: "Emblems", Icon: Shield },
  emblemMatching: { label: "Emblem owners", Icon: ShieldCheck },
  contactExtraction: { label: "Contact extraction", Icon: Contact },
  selectorExtraction: { label: "Selector extraction", Icon: KeyRound },
  entityExtraction: { label: "Entity extraction", Icon: Network },
  relationshipExtraction: { label: "Relationship extraction", Icon: Waypoints },
  eventExtraction: { label: "Event extraction", Icon: CalendarClock },
  signatureExtraction: { label: "Signature extraction", Icon: Signature },
  tableExtraction: { label: "Table extraction", Icon: Table2 },
  textSummarization: { label: "Summaries", Icon: Sparkles },
  languageDetection: { label: "Language detection", Icon: Languages },
  translation: { label: "Translation", Icon: Languages },
};

export const metaFor = (enrichmentType: string) =>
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
