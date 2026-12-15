"use client";

import { Button } from "@/components/ui/button";
import { filesService, useFile } from "@/features/files/api";
import { FileViewerDialog } from "@/features/files/components/file-viewer-dialog";
import type { FileBrowserItem } from "@/features/files/types";
import { labelFor, MarkerIcon } from "@/features/locations/lib/category-icons";
import { colorForValue, type MarkerPalette } from "@/features/locations/lib/marker-style";
import type { LocationFeature, LocationProperties } from "@/features/locations/types";
import { SELECTOR_TYPE_LABELS } from "@/features/entities/types";
import { format } from "date-fns";
import { ArrowLeft, ExternalLink, Hexagon, MapPin, Maximize2, Route, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="flex justify-between gap-3 py-1.5 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right font-medium tabular-nums">{value}</span>
    </div>
  );
}

/** Exact duration: `45s`, `3m 0s`, `1h 3m`. */
function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export type SelectedLocation = LocationProperties & { lng: number; lat: number };

const SHAPE_META: Record<string, { Icon: typeof MapPin; label: string }> = {
  Point: { Icon: MapPin, label: "Point" },
  MultiPoint: { Icon: MapPin, label: "Points" },
  LineString: { Icon: Route, label: "Route" },
  MultiLineString: { Icon: Route, label: "Route" },
  Polygon: { Icon: Hexagon, label: "Area" },
  MultiPolygon: { Icon: Hexagon, label: "Area" },
};

/** A part as a selection: its own point on the shape. */
export function partSelection(part: LocationFeature): SelectedLocation {
  return { ...part.properties, lng: part.properties.longitude ?? 0, lat: part.properties.latitude ?? 0 };
}

/** The parts of a route or area, in sequence; click one to open it. */
function PartsList({ parts, onSelect }: { parts: LocationFeature[]; onSelect: (part: LocationFeature) => void }) {
  return (
    <div className="border-t p-4">
      <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        Parts · {parts.length.toLocaleString()}
      </p>
      <ol className="divide-y divide-border rounded-lg border">
        {parts.map((part) => {
          const shape = SHAPE_META[part.geometry?.type ?? ""] ?? SHAPE_META.Point;
          const p = part.properties;
          return (
            <li key={p.id}>
              <button
                type="button"
                onClick={() => onSelect(part)}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-muted/60"
              >
                <span className="w-6 shrink-0 text-right tabular-nums text-muted-foreground">
                  {(p.sequence ?? 0) + 1}
                </span>
                <shape.Icon size={13} className="shrink-0 text-muted-foreground" />
                <span className="flex-1 truncate">{p.name ?? shape.label}</span>
                {p.dateRecorded && (
                  <span className="shrink-0 text-muted-foreground">{format(new Date(p.dateRecorded), "PP p")}</span>
                )}
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function LocationDetailPanel({
  feature,
  parts,
  palette,
  onClose,
  onSelect,
  onBack,
}: {
  feature: SelectedLocation | null;
  /** The parts of the selected location, or of the route a selected part belongs to. */
  parts: LocationFeature[];
  palette: MarkerPalette;
  onClose: () => void;
  onSelect: (location: SelectedLocation) => void;
  /** Back to the whole route or area, when a part is open and its parent is known. */
  onBack?: () => void;
}) {
  const [viewerOpen, setViewerOpen] = useState(false);
  const { data: file } = useFile(viewerOpen ? (feature?.fileId ?? undefined) : undefined);

  if (!feature) return null;

  const when = feature.dateRecorded ? format(new Date(feature.dateRecorded), "PPpp") : null;
  const preview = feature.fileId ? filesService.getPreviewUrl(feature.fileId, 1200) : null;
  const num = (v: number | null | undefined) => (v === null || v === undefined ? null : Number(v));
  const bearing = num(feature.bearing);
  const velocity = num(feature.velocity);
  const altitude = num(feature.altitude);
  const duration = num(feature.durationSeconds);
  const browserFile: FileBrowserItem | null = file ? { ...file, type: "file" } : null;

  return (
    <>
      <aside className="absolute right-0 top-0 z-30 flex h-full w-96 max-w-[90vw] flex-col border-l bg-popover text-popover-foreground shadow-2xl">
        <div className="flex items-start justify-between gap-2 border-b px-4 py-3">
          <div className="min-w-0">
            {onBack ? (
              <button
                type="button"
                onClick={onBack}
                className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground hover:text-foreground"
              >
                <ArrowLeft size={12} /> Part {(feature.sequence ?? 0) + 1} of {parts.length}
              </button>
            ) : (
              <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                {feature.parentId ? `Part ${(feature.sequence ?? 0) + 1}` : "Location"}
              </p>
            )}
            <p className="flex items-center gap-2 truncate text-sm font-semibold">
              <MarkerIcon
                field="source"
                value={feature.source}
                className="size-4 shrink-0"
                style={{ color: colorForValue(palette, "source", feature.source) }}
              />
              {feature.name ?? labelFor("source", feature.source)}
            </p>
          </div>
          <Button variant="ghost" size="icon" className="size-7 shrink-0" onClick={onClose} aria-label="Close">
            <X className="size-4" />
          </Button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {preview && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={preview} alt="" className="max-h-72 w-full bg-muted object-contain" />
          )}
          <div className="space-y-0.5 p-4">
            <Row label="Source" value={labelFor("source", feature.source)} />
            <Row label="Category" value={feature.category ? labelFor("category", feature.category) : null} />
            <Row
              label="Selector"
              value={
                feature.selectorValue
                  ? `${feature.selectorType ? SELECTOR_TYPE_LABELS[feature.selectorType] : ""} ${feature.selectorValue}`.trim()
                  : null
              }
            />
            <Row label="When" value={when} />
            <Row label="Duration" value={duration !== null ? formatDuration(duration) : null} />
            <Row
              label="Coordinates"
              value={feature.latitude !== null ? `${feature.lat.toFixed(5)}, ${feature.lng.toFixed(5)}` : null}
            />
            <Row label="Bearing" value={bearing !== null ? `${bearing}°` : null} />
            <Row label="Speed" value={velocity !== null ? `${velocity.toFixed(2)} m/s` : null} />
            <Row label="Altitude" value={altitude !== null ? `${altitude.toFixed(0)} m` : null} />
          </div>
          {!feature.parentId && parts.length > 0 && (
            <PartsList parts={parts} onSelect={(part) => onSelect(partSelection(part))} />
          )}
        </div>

        <div className="flex gap-2 border-t p-3">
          {feature.fileId && (
            <Button variant="default" size="sm" className="flex-1" onClick={() => setViewerOpen(true)}>
              <Maximize2 className="size-3.5" /> Open file viewer
            </Button>
          )}
          {feature.imageId && (
            <Button variant="outline" size="sm" asChild>
              <Link href={`/images?id=${feature.imageId}`}>
                <ExternalLink className="size-3.5" /> Similar
              </Link>
            </Button>
          )}
        </div>
      </aside>

      {browserFile && <FileViewerDialog file={browserFile} isOpen={viewerOpen} onOpenChange={setViewerOpen} />}
    </>
  );
}
