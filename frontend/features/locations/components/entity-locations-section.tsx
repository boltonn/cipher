"use client";

import { Pagination } from "@/components/pagination";
import { Section } from "@/features/entities/components/section";
import { useEntityLocations } from "@/features/locations/api";
import { colorFor, labelFor, MarkerIcon } from "@/features/locations/lib/category-icons";
import { PREVIEW_PAGE_SIZE } from "@/hooks/use-client-page";
import { SELECTOR_TYPE_LABELS } from "@/features/entities/types";
import { format } from "date-fns";
import { MapPinned } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

/**
 * "Locations" block on a dossier: where the entity's selectors were seen (a phone's cell towers,
 * a device's photos). Matched through `has_selector`, nothing copied into the graph. Renders
 * nothing until a selector the entity owns has a location.
 */
export function EntityLocationsSection({ entityId }: { entityId: string }) {
  const [page, setPage] = useState(1);
  const { data, isPending, isFetching } = useEntityLocations(entityId, page, PREVIEW_PAGE_SIZE);

  const locations = data?.data ?? [];
  if (isPending || !data?.total) return null;

  return (
    <Section
      title="Locations"
      icon={<MapPinned size={14} className="text-primary" />}
      action={
        <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{data.total.toLocaleString()}</span>
      }
    >
      <ul className="divide-y divide-border rounded-2xl border border-border bg-muted/40">
        {locations.map((location) => (
          <li key={location.id} className="flex items-center gap-3 px-4 py-2.5">
            <MarkerIcon
              field="source"
              value={location.source}
              className="size-3.5 shrink-0"
              style={{ color: colorFor("source", location.source) }}
            />
            <span className="flex-1 truncate text-sm text-foreground">
              {location.name ?? labelFor("source", location.source)}
            </span>
            {location.selectorValue && (
              <span className="shrink-0 truncate text-xs text-muted-foreground">
                {location.selectorType && SELECTOR_TYPE_LABELS[location.selectorType]} {location.selectorValue}
              </span>
            )}
            <span className="shrink-0 text-xs text-muted-foreground">
              {location.dateRecorded ? format(new Date(location.dateRecorded), "PP p") : "Time unknown"}
            </span>
          </li>
        ))}
      </ul>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={data.total}
        itemsPerPage={PREVIEW_PAGE_SIZE}
        onPageChange={setPage}
        isLoading={isFetching}
        className="mt-2 pb-0"
      />
      <Link
        href={`/locations?entityId=${entityId}`}
        className="mt-2 inline-block text-[11px] text-muted-foreground hover:text-foreground"
      >
        Open on the map →
      </Link>
    </Section>
  );
}
