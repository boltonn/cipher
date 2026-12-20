import type { SelectorType } from "@/features/entities/types";

/** Mirrors `cipher.schemas.graph.ontology.LocationSource`. */
export type LocationSource = "nameMention" | "coordinateMention" | "exif" | "geocoded" | "deviceGps" | "cellTower";

export interface LocationProperties {
  id: string;
  name: string | null;
  category: string | null;
  source: LocationSource;
  dateRecorded: string | null;
  /** How long the observation lasted from `dateRecorded` (a call, a stay). */
  durationSeconds: number | null;
  bearing: number | null;
  velocity: number | null;
  altitude: number | null;
  /** A point on the shape (the point itself, or inside a route / area); null for an address with no fix. */
  latitude: number | null;
  longitude: number | null;
  fileId: string | null;
  /** sha256 of the source image, resolved from `fileId` server-side; null if the file isn't an image. */
  imageId: string | null;
  datasetIds: string[];
  /** The location this one is part of (a route's waypoint); top-level locations have none. */
  parentId: string | null;
  /** Order among the parent's parts, from 0. */
  sequence: number | null;
  /** Whose observation this is (the phone a cell tower saw), not in the graph until linked to someone. */
  selectorType: SelectorType | null;
  selectorValue: string | null;
  /** Added client-side from the "colour points by" setting; not sent by the API. */
  markerColor?: string;
}

export interface LocationFeature {
  type: "Feature";
  /** A point, a route (LineString), an area (Polygon) or their Multi forms. */
  geometry: GeoJSON.Geometry | null;
  properties: LocationProperties;
}

export interface LocationFeatureCollection {
  type: "FeatureCollection";
  features: LocationFeature[];
}

export const LOCATION_SOURCES: LocationSource[] = [
  "nameMention",
  "coordinateMention",
  "exif",
  "geocoded",
  "deviceGps",
  "cellTower",
];

/** One object for the whole filter surface, per the app's schema-object convention. */
export interface LocationFilters {
  datasetIds: string[];
  sources: LocationSource[];
  categories: string[];
  dateFrom?: string;
  dateTo?: string;
  /** Only locations seen for this entity's selectors (deep link from a dossier). */
  entityId?: string;
}

export const EMPTY_LOCATION_FILTERS: LocationFilters = {
  datasetIds: [],
  sources: [],
  categories: [],
};

/** Mirrors `cipher.schemas.graph.location.Location` (the fields the dossier list shows). */
export interface Location {
  id: string;
  name: string | null;
  source: LocationSource;
  category: string | null;
  latitude: number | null;
  longitude: number | null;
  dateRecorded: string | null;
  durationSeconds: number | null;
  bearing: number | null;
  velocity: number | null;
  altitude: number | null;
  fileId: string | null;
  datasetIds: string[];
  parentId: string | null;
  sequence: number | null;
  selectorType: SelectorType | null;
  selectorValue: string | null;
  sourceId: string | null;
  geoJson: GeoJSON.Geometry | null;
}

export interface PaginatedLocations {
  total: number;
  page: number;
  limit: number;
  data: Location[];
}

/** [west, south, east, north] */
export type BBox = [number, number, number, number];

/** A country: `code` (ISO alpha-2) is what every country field stores; `name` is what the UI shows. */
export interface Country {
  code: string;
  code3: string | null;
  name: string;
}
