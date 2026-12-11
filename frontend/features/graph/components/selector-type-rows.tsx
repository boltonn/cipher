"use client";

import {
  SELECTOR_TYPE_LABELS,
  type SelectorType,
} from "@/features/entities/types";
import { ToggleRow } from "@/features/graph/components/graph-controls";
import type Graph from "graphology";
import {
  AtSign,
  Bitcoin,
  Car,
  CreditCard,
  Fingerprint,
  Globe,
  IdCard,
  Landmark,
  Mail,
  Network,
  Phone,
  Smartphone,
  Wifi,
  type LucideIcon,
} from "lucide-react";

const SELECTOR_TYPE_ICON: Record<SelectorType, LucideIcon> = {
  phone: Phone,
  email: Mail,
  ip: Network,
  iban: Landmark,
  bankCard: CreditCard,
  passport: IdCard,
  nationalId: IdCard,
  imei: Smartphone,
  imsi: Smartphone,
  macAddress: Wifi,
  socialHandle: AtSign,
  cryptoAddress: Bitcoin,
  licensePlate: Car,
  drivingLicence: IdCard,
  domain: Globe,
};

/** Selector nodes per selector type (nodes the predicate skips aren't counted). */
export function countSelectorTypes(
  graph: Graph | undefined,
  include: (node: string) => boolean = () => true
): Map<SelectorType, number> {
  const counts = new Map<SelectorType, number>();
  graph?.forEachNode((node, attrs) => {
    const type = attrs.selectorType as SelectorType | null | undefined;
    if (attrs.entityType !== "selector" || !type || !include(node)) return;
    counts.set(type, (counts.get(type) ?? 0) + 1);
  });
  return counts;
}

/**
 * One row per selector type in the graph (email, phone, ...), nested under the
 * Selectors row. Hides on the canvas only -- nothing is refetched.
 */
export function SelectorTypeRows({
  counts,
  hidden,
  disabled,
  onChange,
}: {
  counts: Map<SelectorType, number>;
  hidden: SelectorType[];
  /** the Selectors kind itself is unticked */
  disabled?: boolean;
  onChange: (hidden: SelectorType[]) => void;
}) {
  if (counts.size === 0) return null;
  const types = [...counts.entries()].sort((a, b) => b[1] - a[1]);
  return (
    <div className="ml-6 space-y-2 border-l border-border/60 pl-3">
      {types.map(([type, count]) => (
        <ToggleRow
          key={type}
          checked={!hidden.includes(type)}
          disabled={disabled}
          onCheckedChange={(on) =>
            onChange(on ? hidden.filter((t) => t !== type) : [...hidden, type])
          }
          icon={SELECTOR_TYPE_ICON[type] ?? Fingerprint}
          label={SELECTOR_TYPE_LABELS[type] ?? type}
          count={count}
        />
      ))}
    </div>
  );
}
