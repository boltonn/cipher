"use client";

import { Section } from "@/features/entities/components/section";
import { useSamePhone } from "@/features/entities/hooks/use-entities";
import { Phone } from "lucide-react";
import Link from "next/link";
import { entityLabel } from "@/features/entities/lib/entity-label";

/**
 * Other phone selectors that are this number written differently -- with or without its country
 * code. Shown only when there are some; linking them stays the analyst's call, since one of the
 * spellings never stated its country.
 */
export function SamePhone({ entityId }: { entityId: string }) {
  const { data = [] } = useSamePhone(entityId, true);
  if (data.length === 0) return null;
  return (
    <Section
      id="same-phone"
      title="Same number written differently"
      icon={<Phone size={14} className="text-primary" />}
    >
      <p className="mb-2 text-xs text-muted-foreground">
        These end in the same digits, written with or without a country code.
      </p>
      <ul className="divide-y divide-border/60 overflow-hidden rounded-lg border border-border">
        {data.map((selector) => (
          <li key={selector.id}>
            <Link
              href={`/entities/${selector.id}`}
              className="flex items-center justify-between px-3 py-2 text-sm hover:bg-muted/40"
            >
              <span className="font-mono text-foreground">{entityLabel(selector.displayName)}</span>
              <span className="text-[11px] text-muted-foreground">Open</span>
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}
