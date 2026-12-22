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
  Package,
  Network,
  Phone,
  Smartphone,
  Wifi,
  User,
  UsersRound,
  type LucideIcon,
  type LucideProps,
} from "lucide-react";
import { forwardRef } from "react";

/** Type icons sit at 11-13px, where Lucide's default stroke reads faint: draw them a touch heavier. */
const typeIcon = (Icon: LucideIcon): LucideIcon => {
  const TypeIcon = forwardRef<SVGSVGElement, LucideProps>((props, ref) => (
    <Icon ref={ref} strokeWidth={2.25} {...props} />
  ));
  TypeIcon.displayName = `TypeIcon(${Icon.displayName ?? "Icon"})`;
  return TypeIcon;
};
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
    Icon: typeIcon(User),
    color: "#38bdf8",
    textClass: "text-sky-800 dark:text-sky-300",
    bgClass: "bg-sky-500/[0.06] dark:bg-sky-500/10",
    borderClass: "border-sky-500/70 dark:border-sky-500/30",
    markClass: "bg-sky-400/25 decoration-sky-400/60",
  },
  organization: {
    label: "Organization",
    Icon: typeIcon(Building2),
    color: "#a78bfa",
    textClass: "text-violet-800 dark:text-violet-300",
    bgClass: "bg-violet-500/[0.06] dark:bg-violet-500/10",
    borderClass: "border-violet-500/70 dark:border-violet-500/30",
    markClass: "bg-violet-400/25 decoration-violet-400/60",
  },
  /** fuchsia -- a named offering, kept apart from its maker's violet */
  product: {
    label: "Product",
    Icon: typeIcon(Package),
    color: "#e879f9",
    textClass: "text-fuchsia-800 dark:text-fuchsia-300",
    bgClass: "bg-fuchsia-500/[0.06] dark:bg-fuchsia-500/10",
    borderClass: "border-fuchsia-500/70 dark:border-fuchsia-500/30",
    markClass: "bg-fuchsia-400/25 decoration-fuchsia-400/60",
  },
  location: {
    label: "Location",
    Icon: typeIcon(MapPin),
    color: "#2dd4bf",
    textClass: "text-teal-800 dark:text-teal-300",
    bgClass: "bg-teal-500/[0.06] dark:bg-teal-500/10",
    borderClass: "border-teal-500/70 dark:border-teal-500/30",
    markClass: "bg-teal-400/25 decoration-teal-400/60",
  },
  selector: {
    label: "Selector",
    Icon: typeIcon(Fingerprint),
    color: "#f472b6",
    textClass: "text-pink-800 dark:text-pink-300",
    bgClass: "bg-pink-500/[0.06] dark:bg-pink-500/10",
    borderClass: "border-pink-500/70 dark:border-pink-500/30",
    markClass: "bg-pink-400/25 decoration-pink-400/60",
  },
  group: {
    label: "Group",
    Icon: typeIcon(UsersRound),
    color: "#f87171",
    textClass: "text-red-800 dark:text-red-300",
    bgClass: "bg-red-500/[0.06] dark:bg-red-500/10",
    borderClass: "border-red-500/70 dark:border-red-500/30",
    markClass: "bg-red-400/25 decoration-red-400/60",
  },
  vehicle: {
    label: "Vehicle",
    Icon: typeIcon(CarFront),
    color: "#94a3b8",
    textClass: "text-foreground dark:text-slate-300",
    bgClass: "bg-slate-500/[0.06] dark:bg-slate-500/10",
    borderClass: "border-slate-500/70 dark:border-slate-500/30",
    markClass: "bg-slate-400/25 decoration-slate-400/60",
  },
  /** lime -- distinct from the others and from amber */
  event: {
    label: "Event",
    Icon: typeIcon(CalendarDays),
    color: "#a3e635",
    textClass: "text-lime-800 dark:text-lime-300",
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
  phone: { label: SELECTOR_TYPE_LABELS.phone, Icon: typeIcon(Phone) },
  email: { label: SELECTOR_TYPE_LABELS.email, Icon: typeIcon(Mail) },
  ip: { label: SELECTOR_TYPE_LABELS.ip, Icon: typeIcon(Network) },
  iban: { label: SELECTOR_TYPE_LABELS.iban, Icon: typeIcon(Landmark) },
  bankCard: { label: SELECTOR_TYPE_LABELS.bankCard, Icon: typeIcon(CreditCard) },
  passport: { label: SELECTOR_TYPE_LABELS.passport, Icon: typeIcon(BookUser) },
  nationalId: { label: SELECTOR_TYPE_LABELS.nationalId, Icon: typeIcon(IdCard) },
  imei: { label: SELECTOR_TYPE_LABELS.imei, Icon: typeIcon(Smartphone) },
  imsi: { label: SELECTOR_TYPE_LABELS.imsi, Icon: typeIcon(Smartphone) },
  macAddress: { label: SELECTOR_TYPE_LABELS.macAddress, Icon: typeIcon(Wifi) },
  socialHandle: { label: SELECTOR_TYPE_LABELS.socialHandle, Icon: typeIcon(AtSign) },
  cryptoAddress: { label: SELECTOR_TYPE_LABELS.cryptoAddress, Icon: typeIcon(Bitcoin) },
  licensePlate: { label: SELECTOR_TYPE_LABELS.licensePlate, Icon: typeIcon(Car) },
  drivingLicence: { label: SELECTOR_TYPE_LABELS.drivingLicence, Icon: typeIcon(CarFront) },
  domain: { label: SELECTOR_TYPE_LABELS.domain, Icon: typeIcon(Globe) },
};

/** Icon for an entity, refined by selector kind where one is known. */
export function entityGlyph(entityType: EntityType, selectorType?: SelectorType | null): LucideIcon {
  if (entityType === "selector" && selectorType) {
    return SELECTOR_TYPE_META[selectorType]?.Icon ?? Fingerprint;
  }
  return ENTITY_TYPE_META[entityType].Icon;
}
