"use client";

import { useLocationParts, useLocations } from "@/features/locations/api";
import { LocationDetailPanel, type SelectedLocation } from "@/features/locations/components/location-detail-panel";
import { LocationsControls } from "@/features/locations/components/locations-controls";
import { LocationsMap } from "@/features/locations/components/locations-map";
import { useMarkerPalette } from "@/features/locations/lib/use-marker-palette";
import { EMPTY_LOCATION_FILTERS, type BBox, type LocationFilters } from "@/features/locations/types";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";
import { useState } from "react";

/** Server also caps at this; past it the map asks the user to zoom in or filter. */
const RESULT_CAP = 10000;

export default function LocationsPage({ searchParams }: { searchParams: PageSearchParams }) {
  const entityId = usePageSearchParams(searchParams).get("entityId") ?? undefined;
  const [filters, setFilters] = useState<LocationFilters>({ ...EMPTY_LOCATION_FILTERS, entityId });
  const [bbox, setBbox] = useState<BBox>();
  const [selected, setSelected] = useState<SelectedLocation | null>(null);
  // The route or area whose part is open, so "back" returns to it and its parts stay drawn.
  const [whole, setWhole] = useState<SelectedLocation | null>(null);
  const palette = useMarkerPalette();

  const { data, isFetching } = useLocations(filters, bbox);
  const features = data?.features ?? [];
  const { data: partsData } = useLocationParts(selected ? (selected.parentId ?? selected.id) : undefined);
  const parts = selected ? (partsData?.features ?? []) : [];

  const select = (location: SelectedLocation | null) => {
    setWhole(location?.parentId ? (whole ?? selected) : null);
    setSelected(location);
  };

  return (
    <div className="relative h-full w-full">
      <LocationsMap features={features} parts={parts} palette={palette} onBoundsChange={setBbox} onSelect={select} />
      <LocationsControls
        filters={filters}
        onChange={setFilters}
        features={features}
        palette={palette}
        capped={features.length >= RESULT_CAP}
        isFetching={isFetching}
      />
      <LocationDetailPanel
        feature={selected}
        parts={parts}
        palette={palette}
        onClose={() => select(null)}
        onSelect={select}
        onBack={whole && selected?.parentId === whole.id ? () => select(whole) : undefined}
      />
    </div>
  );
}
