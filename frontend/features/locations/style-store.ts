import { HAS_OFFLINE_MAP, MAP_FILE_URL } from "@/features/locations/lib/offline-map";
import type { ColorField } from "@/features/locations/lib/marker-style";
import { layers, namedFlavor } from "@protomaps/basemaps";
import maplibregl, { type StyleSpecification } from "maplibre-gl";
import { Protocol } from "pmtiles";
import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * Bare raster styles carry no `glyphs` source and no text layers, so MapLibre
 * never fetches a font atlas -- the map works with nothing but the tile
 * server. Cluster counts are drawn as HTML markers (see `locations-map.tsx`),
 * which use the browser's own fonts, so they survive offline too.
 */
function raster(tiles: string[], attribution = ""): StyleSpecification {
  return {
    version: 8,
    sources: { base: { type: "raster", tiles, tileSize: 256, attribution } },
    layers: [{ id: "base", type: "raster", source: "base" }],
  };
}

if (HAS_OFFLINE_MAP) maplibregl.addProtocol("pmtiles", new Protocol().tile);

/** The map in that file, drawn with the fonts and icons in `public/map`. */
function offline(flavor: "light" | "grayscale" | "dark"): StyleSpecification {
  const assets = `${window.location.origin}/map`;
  return {
    version: 8,
    glyphs: `${assets}/fonts/{fontstack}/{range}.pbf`,
    sprite: `${assets}/sprites/${flavor}`,
    sources: {
      base: { type: "vector", url: `pmtiles://${MAP_FILE_URL}`, attribution: "Protomaps © OpenStreetMap" },
    },
    layers: layers("base", namedFlavor(flavor), { lang: "en" }),
  };
}

export interface MapStyleOption {
  id: string;
  label: string;
  /** A MapLibre style: a hosted style-JSON URL, or an inline spec. */
  style: () => string | StyleSpecification;
}

// Every basemap is overridable per network in .env.local (read at build time); unset = the public default.
// Raster settings are tile URL templates ({z}/{x}/{y}); light/dark are MapLibre style-JSON URLs.
const MAP_TILES = process.env.NEXT_PUBLIC_MAP_TILES_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const MAP_LIGHT_STYLE =
  process.env.NEXT_PUBLIC_MAP_LIGHT_STYLE_URL || "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";
const MAP_DARK_STYLE =
  process.env.NEXT_PUBLIC_MAP_DARK_STYLE_URL || "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const MAP_SATELLITE_TILES =
  process.env.NEXT_PUBLIC_MAP_SATELLITE_TILES_URL ||
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";

const SATELLITE: MapStyleOption = { id: "satellite", label: "Satellite", style: () => raster([MAP_SATELLITE_TILES]) };

export const MAP_STYLES: MapStyleOption[] = HAS_OFFLINE_MAP
  ? [
      { id: "map", label: "Map", style: () => offline("light") },
      { id: "light", label: "Light", style: () => offline("grayscale") },
      { id: "dark", label: "Dark", style: () => offline("dark") },
      ...(process.env.NEXT_PUBLIC_MAP_SATELLITE_TILES_URL ? [SATELLITE] : []),
    ]
  : [
      { id: "map", label: "Map", style: () => raster([MAP_TILES]) },
      { id: "light", label: "Light", style: () => MAP_LIGHT_STYLE },
      { id: "dark", label: "Dark", style: () => MAP_DARK_STYLE },
      SATELLITE,
    ];

export function mapStyle(id: string): string | StyleSpecification {
  return (MAP_STYLES.find((s) => s.id === id) ?? MAP_STYLES[0]).style();
}

interface MapStyleState {
  styleId: string;
  setStyleId: (styleId: string) => void;
  colorField: ColorField;
  setColorField: (colorField: ColorField) => void;
}

export const useMapStyleStore = create<MapStyleState>()(
  persist(
    (set) => ({
      styleId: MAP_STYLES[0].id,
      setStyleId: (styleId) => set({ styleId }),
      colorField: "source",
      setColorField: (colorField) => set({ colorField }),
    }),
    { name: "locations-map-v3" }
  )
);
