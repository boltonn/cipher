"use client";

import { PageLoading } from "@/components/page-loading";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { useLocation, useLocationParts, useLocations } from "@/features/locations/api";
import { LocationDetailPanel, type SelectedLocation } from "@/features/locations/components/location-detail-panel";
import { LocationsControls } from "@/features/locations/components/locations-controls";
import { LocationsMap } from "@/features/locations/components/locations-map";
import { useMarkerPalette } from "@/features/locations/lib/use-marker-palette";
import { EMPTY_LOCATION_FILTERS, type BBox, type Location, type LocationFilters } from "@/features/locations/types";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";
import { useState } from "react";

/** Server also caps at this; past it the map asks the user to zoom in or filter. */
const RESULT_CAP = 10000;

function toSelection(location: Location): SelectedLocation {
  return { ...location, imageId: null, lng: location.longitude ?? 0, lat: location.latitude ?? 0 };
}

/** `?locationId=` opens that place; `?entityId=` keeps the map to one entity's locations. */
export default function LocationsPage({ searchParams }: { searchParams: PageSearchParams }) {
  const params = usePageSearchParams(searchParams);
  const locationId = params.get("locationId") ?? undefined;
  const { data: location, isLoading } = useLocation(locationId);
  if (isLoading) return <PageLoading />;
  return <LocationsView key={locationId} entityId={params.get("entityId") ?? undefined} location={location} />;
}

function LocationsView({ entityId, location }: { entityId?: string; location?: Location }) {
  // A link to one entity or place starts with every dataset, since it may sit outside the selection.
  const scope = useDatasetScope(undefined, { startWithAll: !!entityId || !!location });
  const [ownFilters, setOwnFilters] = useState<LocationFilters>({ ...EMPTY_LOCATION_FILTERS, entityId });
  const filters: LocationFilters = { ...ownFilters, datasetIds: scope.datasetIds };
  const setFilters = (next: LocationFilters) => {
    setOwnFilters(next);
    if (next.datasetIds !== scope.datasetIds) scope.setDatasetIds(next.datasetIds);
  };
  const [bbox, setBbox] = useState<BBox>();
  const [selected, setSelected] = useState<SelectedLocation | null>(() => (location ? toSelection(location) : null));
  // The route or area whose part is open, so "back" returns to it and its parts stay drawn.
  const [whole, setWhole] = useState<SelectedLocation | null>(null);
  const palette = useMarkerPalette();

  const { data, isFetching } = useLocations(filters, scope.isPending ? undefined : bbox);
  const features = data?.features ?? [];
  const { data: partsData } = useLocationParts(selected ? (selected.parentId ?? selected.id) : undefined);
  const parts = selected ? (partsData?.features ?? []) : [];

  const select = (location: SelectedLocation | null) => {
    setWhole(location?.parentId ? (whole ?? selected) : null);
    setSelected(location);
  };

  return (
    <div className="relative h-full w-full">
      <LocationsMap
        features={features}
        parts={parts}
        palette={palette}
        initialCenter={
          location?.longitude != null && location.latitude != null ? [location.longitude, location.latitude] : undefined
        }
        onBoundsChange={setBbox}
        onSelect={select}
      />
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
