"use client";

import { cn } from "@/lib/utils";
import {
  Baby,
  Banknote,
  Bookmark,
  Briefcase,
  Building2,
  CalendarDays,
  Camera,
  Car,
  CreditCard,
  FileSpreadsheet,
  FileText,
  Flag,
  Gavel,
  Globe,
  GraduationCap,
  Heart,
  House,
  IdCard,
  Image,
  KeyRound,
  Landmark,
  Laptop,
  Lock,
  type LucideIcon,
  Mail,
  MapPin,
  MessageSquare,
  Newspaper,
  Package,
  Phone,
  Pill,
  Plane,
  QrCode,
  Receipt,
  Scale,
  ScanText,
  Shield,
  Ship,
  ShoppingCart,
  Signature,
  Smartphone,
  SquareDashed,
  Star,
  Stethoscope,
  Tag,
  Ticket,
  TrainFront,
  TriangleAlert,
  User,
  Users,
  Utensils,
  Video,
  Wallet,
} from "lucide-react";
import { tagWords } from "./tag-name";
import type { TagDefinition } from "./types";

/** The icons a tag can carry, by the name stored on the tag (lucide, kebab-case). */
export const TAG_ICONS: Record<string, LucideIcon> = {
  "id-card": IdCard,
  "scan-text": ScanText,
  "square-dashed": SquareDashed,
  "calendar-days": CalendarDays,
  receipt: Receipt,
  "file-text": FileText,
  "file-spreadsheet": FileSpreadsheet,
  signature: Signature,
  newspaper: Newspaper,
  mail: Mail,
  "message-square": MessageSquare,
  phone: Phone,
  smartphone: Smartphone,
  laptop: Laptop,
  camera: Camera,
  image: Image,
  video: Video,
  "qr-code": QrCode,
  user: User,
  users: Users,
  baby: Baby,
  heart: Heart,
  briefcase: Briefcase,
  "graduation-cap": GraduationCap,
  stethoscope: Stethoscope,
  pill: Pill,
  banknote: Banknote,
  "credit-card": CreditCard,
  wallet: Wallet,
  "shopping-cart": ShoppingCart,
  package: Package,
  ticket: Ticket,
  plane: Plane,
  "train-front": TrainFront,
  ship: Ship,
  car: Car,
  "map-pin": MapPin,
  globe: Globe,
  house: House,
  "building-2": Building2,
  landmark: Landmark,
  utensils: Utensils,
  shield: Shield,
  scale: Scale,
  gavel: Gavel,
  lock: Lock,
  "key-round": KeyRound,
  "triangle-alert": TriangleAlert,
  flag: Flag,
  star: Star,
  bookmark: Bookmark,
};

/** A tag's icon, or the plain tag icon when it has none (or an unknown name). */
export function TagIcon({ icon, className }: { icon: string | null | undefined; className?: string }) {
  const Icon = (icon && TAG_ICONS[icon]) || Tag;
  return <Icon className={cn("size-3 shrink-0", className)} aria-hidden />;
}

/** Icon name by tag name, from the vocabulary. */
export function tagIconLookup(definitions: TagDefinition[]): (tag: string) => string | null {
  const icons = new Map(definitions.map((definition) => [definition.name, definition.icon]));
  return (tag) => icons.get(tag) ?? null;
}

/** Words that point to each icon, for suggesting one from a new tag's name and description. */
const ICON_KEYWORDS: Record<string, string[]> = {
  "id-card": ["id", "identity", "passport", "license", "licence", "badge"],
  "scan-text": ["text", "ocr", "scan"],
  "calendar-days": ["event", "calendar", "meeting", "appointment", "schedule"],
  receipt: ["receipt", "invoice", "bill"],
  "file-text": ["document", "letter", "report", "memo", "contract", "form"],
  "file-spreadsheet": ["spreadsheet", "table", "excel", "csv"],
  signature: ["signature", "signed"],
  newspaper: ["news", "article", "newspaper"],
  mail: ["email", "mail", "envelope"],
  "message-square": ["message", "chat", "sms"],
  phone: ["phone", "call"],
  smartphone: ["smartphone", "mobile", "screenshot"],
  laptop: ["laptop", "computer", "desktop"],
  camera: ["camera", "photo", "selfie"],
  image: ["image", "picture", "meme"],
  video: ["video", "movie", "film"],
  "qr-code": ["qr", "barcode"],
  user: ["person", "portrait", "face"],
  users: ["group", "crowd", "team"],
  baby: ["baby", "child", "kid"],
  heart: ["love", "romance", "wedding"],
  briefcase: ["work", "job", "business", "employment"],
  "graduation-cap": ["school", "education", "diploma", "degree", "university"],
  stethoscope: ["medical", "health", "doctor", "hospital"],
  pill: ["drug", "medication", "pill", "prescription"],
  banknote: ["cash", "money", "currency", "banknote"],
  "credit-card": ["card", "credit", "debit", "payment", "bank"],
  wallet: ["wallet", "crypto", "bitcoin"],
  "shopping-cart": ["shopping", "purchase", "order", "cart"],
  package: ["package", "parcel", "shipping", "delivery"],
  ticket: ["ticket", "concert", "admission"],
  plane: ["flight", "plane", "airline", "boarding", "airport"],
  "train-front": ["train", "rail", "metro", "subway"],
  ship: ["ship", "boat", "cruise", "ferry"],
  car: ["car", "vehicle", "plate", "truck"],
  "map-pin": ["location", "place", "address", "map"],
  globe: ["travel", "country", "international", "visa"],
  house: ["home", "house", "residence"],
  "building-2": ["building", "office", "company"],
  landmark: ["government", "embassy", "landmark"],
  utensils: ["food", "restaurant", "meal"],
  shield: ["security", "police", "military"],
  scale: ["legal", "law"],
  gavel: ["court", "judge", "lawsuit"],
  lock: ["password", "encrypted", "secret", "private"],
  "key-round": ["key", "credential", "login"],
  "triangle-alert": ["warning", "alert", "threat", "danger", "weapon"],
  flag: ["flag", "flagged", "important"],
  star: ["favorite", "favourite", "star"],
  bookmark: ["bookmark", "saved"],
};

/** The icon whose keywords best match a tag's name (counted twice) and description; null when none match. */
export function suggestTagIcon(name: string, description: string): string | null {
  const hits = (words: string[], keyword: string) =>
    words.filter((word) => word === keyword || (keyword.length >= 4 && word.startsWith(keyword))).length;
  const nameWords = tagWords(name);
  const descriptionWords = tagWords(description);
  let best: string | null = null;
  let bestScore = 0;
  for (const [icon, keywords] of Object.entries(ICON_KEYWORDS)) {
    const score = keywords.reduce((sum, k) => sum + 2 * hits(nameWords, k) + hits(descriptionWords, k), 0);
    if (score > bestScore) [best, bestScore] = [icon, score];
  }
  return best;
}
