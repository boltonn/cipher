/** Mirrors `cipher.schemas.graph.ontology.LocationSource`. */
export type LocationSource = "nameMention" | "coordinateMention" | "exif" | "geocoded" | "deviceGps";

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
  fileId: string | null;
  /** sha256 of the source image, resolved from `fileId` server-side; null if the file isn't an image. */
  imageId: string | null;
  datasetId: string | null;
  /** Added client-side from the "colour points by" setting; not sent by the API. */
  markerColor?: string;
}

export interface LocationFeature {
  type: "Feature";
  geometry: { type: "Point"; coordinates: [number, number] } | null;
  properties: LocationProperties;
}

export interface LocationFeatureCollection {
  type: "FeatureCollection";
  features: LocationFeature[];
}

export const LOCATION_SOURCES: LocationSource[] = ["nameMention", "coordinateMention", "exif", "geocoded", "deviceGps"];

/** One object for the whole filter surface, per the app's schema-object convention. */
export interface LocationFilters {
  datasetIds: string[];
  sources: LocationSource[];
  categories: string[];
  dateFrom?: string;
  dateTo?: string;
}

export const EMPTY_LOCATION_FILTERS: LocationFilters = {
  datasetIds: [],
  sources: [],
  categories: [],
};

/** [west, south, east, north] */
export type BBox = [number, number, number, number];

/** A country: `code` (ISO alpha-2) is what every country field stores; `name` is what the UI shows. */
export interface Country {
  code: string;
  code3: string | null;
  name: string;
}
