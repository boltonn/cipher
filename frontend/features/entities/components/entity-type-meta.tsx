import {
  SELECTOR_TYPE_LABELS,
  type EntityType,
  type GraphNodeType,
  type SelectorType,
} from "@/features/entities/types";
import {
  AtSign,
  Bitcoin,
  Building2,
  CalendarDays,
  Car,
  CarFront,
  Globe,
  CreditCard,
  Fingerprint,
  BookUser,
  IdCard,
  Landmark,
  Mail,
  MapPin,
  Network,
  Phone,
  Smartphone,
  Wifi,
  User,
  UsersRound,
  type LucideIcon,
} from "lucide-react";

/**
 * The four entity types need four visually distinct colors (graph nodes, badges,
 * mention marks). There is no 4-way semantic token set for this in globals.css,
 * so a small documented palette lives here -- analogous to the documented
 * cyan/indigo exception in the search feature. Amber is intentionally NOT used:
 * it is reserved for AI/ML annotation surfaces.
 */
export interface EntityTypeMeta {
  label: string;
  Icon: LucideIcon;
  /** hex used by the SVG graph nodes */
  color: string;
  /** tailwind classes for badges / mention marks */
  textClass: string;
  bgClass: string;
  borderClass: string;
  markClass: string;
}

export const ENTITY_TYPE_META: Record<EntityType, EntityTypeMeta> = {
  person: {
    label: "Person",
    Icon: User,
    color: "#38bdf8",
    textClass: "text-sky-700 dark:text-sky-300",
    bgClass: "bg-sky-500/[0.06] dark:bg-sky-500/10",
    borderClass: "border-sky-500/70 dark:border-sky-500/30",
    markClass: "bg-sky-400/25 decoration-sky-400/60",
  },
  organization: {
    label: "Organization",
    Icon: Building2,
    color: "#a78bfa",
    textClass: "text-violet-700 dark:text-violet-300",
    bgClass: "bg-violet-500/[0.06] dark:bg-violet-500/10",
    borderClass: "border-violet-500/70 dark:border-violet-500/30",
    markClass: "bg-violet-400/25 decoration-violet-400/60",
  },
  location: {
    label: "Location",
    Icon: MapPin,
    color: "#2dd4bf",
    textClass: "text-teal-700 dark:text-teal-300",
    bgClass: "bg-teal-500/[0.06] dark:bg-teal-500/10",
    borderClass: "border-teal-500/70 dark:border-teal-500/30",
    markClass: "bg-teal-400/25 decoration-teal-400/60",
  },
  selector: {
    label: "Selector",
    Icon: Fingerprint,
    color: "#f472b6",
    textClass: "text-pink-700 dark:text-pink-300",
    bgClass: "bg-pink-500/[0.06] dark:bg-pink-500/10",
    borderClass: "border-pink-500/70 dark:border-pink-500/30",
    markClass: "bg-pink-400/25 decoration-pink-400/60",
  },
  group: {
    label: "Group",
    Icon: UsersRound,
    color: "#f87171",
    textClass: "text-red-700 dark:text-red-300",
    bgClass: "bg-red-500/[0.06] dark:bg-red-500/10",
    borderClass: "border-red-500/70 dark:border-red-500/30",
    markClass: "bg-red-400/25 decoration-red-400/60",
  },
  vehicle: {
    label: "Vehicle",
    Icon: CarFront,
    color: "#94a3b8",
    textClass: "text-foreground dark:text-slate-300",
    bgClass: "bg-slate-500/[0.06] dark:bg-slate-500/10",
    borderClass: "border-slate-500/70 dark:border-slate-500/30",
    markClass: "bg-slate-400/25 decoration-slate-400/60",
  },
  /** lime -- distinct from the others and from amber */
  event: {
    label: "Event",
    Icon: CalendarDays,
    color: "#a3e635",
    textClass: "text-lime-700 dark:text-lime-300",
    bgClass: "bg-lime-500/[0.06] dark:bg-lime-500/10",
    borderClass: "border-lime-500/70 dark:border-lime-500/30",
    markClass: "bg-lime-400/25 decoration-lime-400/60",
  },
};

/** Graph-node palette: the same as the entity types (an added event is an entity). */
export const GRAPH_NODE_TYPE_META: Record<GraphNodeType, EntityTypeMeta> = ENTITY_TYPE_META;

/**
 * Per-kind icon for a selector. A selector node/badge is far more legible when
 * a phone reads as a phone and an email as an envelope, rather than every
 * selector being the same fingerprint glyph. Colour still comes from
 * `ENTITY_TYPE_META.selector` -- this only varies the icon and label.
 */
export const SELECTOR_TYPE_META: Record<SelectorType, { label: string; Icon: LucideIcon }> = {
  phone: { label: SELECTOR_TYPE_LABELS.phone, Icon: Phone },
  email: { label: SELECTOR_TYPE_LABELS.email, Icon: Mail },
  ip: { label: SELECTOR_TYPE_LABELS.ip, Icon: Network },
  iban: { label: SELECTOR_TYPE_LABELS.iban, Icon: Landmark },
  bankCard: { label: SELECTOR_TYPE_LABELS.bankCard, Icon: CreditCard },
  passport: { label: SELECTOR_TYPE_LABELS.passport, Icon: BookUser },
  nationalId: { label: SELECTOR_TYPE_LABELS.nationalId, Icon: IdCard },
  imei: { label: SELECTOR_TYPE_LABELS.imei, Icon: Smartphone },
  imsi: { label: SELECTOR_TYPE_LABELS.imsi, Icon: Smartphone },
  macAddress: { label: SELECTOR_TYPE_LABELS.macAddress, Icon: Wifi },
  socialHandle: { label: SELECTOR_TYPE_LABELS.socialHandle, Icon: AtSign },
  cryptoAddress: { label: SELECTOR_TYPE_LABELS.cryptoAddress, Icon: Bitcoin },
  licensePlate: { label: SELECTOR_TYPE_LABELS.licensePlate, Icon: Car },
  drivingLicence: { label: SELECTOR_TYPE_LABELS.drivingLicence, Icon: CarFront },
  domain: { label: SELECTOR_TYPE_LABELS.domain, Icon: Globe },
};

/** Icon for an entity, refined by selector kind where one is known. */
export function entityGlyph(entityType: EntityType, selectorType?: SelectorType | null): LucideIcon {
  if (entityType === "selector" && selectorType) {
    return SELECTOR_TYPE_META[selectorType]?.Icon ?? Fingerprint;
  }
  return ENTITY_TYPE_META[entityType].Icon;
}
