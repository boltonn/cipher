import type {
  BBox,
  Country,
  Location,
  LocationFeatureCollection,
  LocationFilters,
  PaginatedLocations,
} from "@/features/locations/types";
import { apiClient } from "@/lib/api-client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

const locationsBaseURL = "/locations";

export const locationsService = {
  // GET /locations -> GeoJSON FeatureCollection
  list: (filters: LocationFilters, bbox?: BBox): Promise<LocationFeatureCollection> =>
    apiClient
      .get<LocationFeatureCollection>(locationsBaseURL, {
        params: {
          bbox: bbox ? bbox.join(",") : undefined,
          datasetIds: filters.datasetIds.length ? filters.datasetIds : undefined,
          sources: filters.sources.length ? filters.sources : undefined,
          categories: filters.categories.length ? filters.categories : undefined,
          dateFrom: filters.dateFrom,
          dateTo: filters.dateTo,
          entityId: filters.entityId,
          limit: 10000,
        },
      })
      .then((res) => res.data),

  // GET /locations?parentId= -> a location's parts (route waypoints, areas), in sequence
  parts: (parentId: string): Promise<LocationFeatureCollection> =>
    apiClient
      .get<LocationFeatureCollection>(locationsBaseURL, { params: { parentId, limit: 10000 } })
      .then((res) => res.data),

  // GET /entities/{id}/locations -> one page of locations seen for the entity's selectors
  forEntity: (entityId: string, page: number, limit: number): Promise<PaginatedLocations> =>
    apiClient
      .get<PaginatedLocations>(`/entities/${entityId}/locations`, { params: { page, limit } })
      .then((res) => res.data),

  // GET /locations/{id}
  getById: (id: string): Promise<Location> =>
    apiClient.get<Location>(`${locationsBaseURL}/${id}`).then((res) => res.data),

  countries: (): Promise<Country[]> =>
    apiClient.get<Country[]>(`${locationsBaseURL}/countries`).then((res) => res.data),

  // GET /locations/categories -> distinct categories, most common first
  categories: (): Promise<string[]> =>
    apiClient.get<string[]>(`${locationsBaseURL}/categories`).then((res) => res.data),
};

/** Points for the current filters + map viewport. `bbox` changes on pan/zoom. */
export function useLocations(filters: LocationFilters, bbox: BBox | undefined) {
  return useQuery({
    queryKey: ["locations", filters, bbox],
    queryFn: () => locationsService.list(filters, bbox),
    enabled: !!bbox,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

/** The parts of the selected location (empty for a plain point). */
export function useLocationParts(parentId: string | undefined) {
  return useQuery({
    queryKey: ["locations", "parts", parentId],
    queryFn: () => locationsService.parts(parentId!),
    enabled: !!parentId,
    staleTime: 30_000,
  });
}

/** One location by id (a deep link to it). */
export function useLocation(id: string | undefined) {
  return useQuery({
    queryKey: ["locations", "one", id],
    queryFn: () => locationsService.getById(id!),
    enabled: !!id,
    staleTime: 30_000,
  });
}

/** One page of the locations seen for an entity's selectors (the dossier preview). */
export function useEntityLocations(entityId: string, page: number, limit: number) {
  return useQuery({
    queryKey: ["locations", "entity", entityId, page, limit],
    queryFn: () => locationsService.forEntity(entityId, page, limit),
    placeholderData: keepPreviousData,
  });
}

/** Distinct categories present among locations, for the category filter. */
export function useLocationCategories() {
  return useQuery({
    queryKey: ["locations", "categories"],
    queryFn: locationsService.categories,
    staleTime: 5 * 60_000,
  });
}

/** Every country (alpha-2 code stored, name shown); fixed data, fetched once. */
export function useCountries() {
  return useQuery({
    queryKey: ["locations", "countries"],
    queryFn: locationsService.countries,
    staleTime: Infinity,
  });
}
