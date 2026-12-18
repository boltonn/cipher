"use client";

import type { DiscoverableMatches } from "@/features/datasets/types";
import { cn } from "@/lib/utils";
import { Loader2, Lock } from "lucide-react";

function listNames(names: string[]): string {
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
}

const NOTE_CLASS =
  "flex items-start gap-2 rounded-lg border border-dashed border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground";

/** Discoverable datasets the reader isn't a member of that also have a match -- names, never content. */
export function DiscoverableMatchesNote({
  discoverableMatches,
  isChecking,
  lead = "Also found in",
  className,
}: {
  discoverableMatches?: DiscoverableMatches;
  isChecking: boolean;
  /** What was found, e.g. "Similar faces are also in". */
  lead?: string;
  className?: string;
}) {
  if (isChecking) {
    return (
      <div className={cn(NOTE_CLASS, className)}>
        <Loader2 size={13} className="mt-px shrink-0 animate-spin" aria-hidden />
        <p>Checking discoverable datasets…</p>
      </div>
    );
  }
  const names = discoverableMatches?.datasets.map((dataset) => dataset.datasetName) ?? [];
  if (!names.length) return null;
  return (
    <div className={cn(NOTE_CLASS, className)}>
      <Lock size={13} className="mt-px shrink-0" aria-hidden />
      <p>
        {lead} <span className="font-medium text-foreground">{listNames(names)}</span>, which you don&apos;t have access
        to. Ask an admin to add you.
      </p>
    </div>
  );
}

/** A locked grid tile standing in for matches in one discoverable dataset: its name only, no crop or thumbnail. */
export function DiscoverableMatchTile({ datasetName, noun }: { datasetName: string; noun: string }) {
  return (
    <div className="flex aspect-square flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed border-border bg-muted/40 p-3 text-center text-xs text-muted-foreground">
      <Lock size={16} aria-hidden />
      <p>
        A matching {noun} in <span className="font-medium text-foreground">{datasetName}</span>
      </p>
      <p>You don&apos;t have access</p>
    </div>
  );
}

/** Grid pages (faces, images): one locked tile per matching discoverable dataset, above the results. */
export function DiscoverableMatchTiles({
  discoverableMatches,
  isChecking,
  noun,
  className,
}: {
  discoverableMatches?: DiscoverableMatches;
  isChecking: boolean;
  noun: string;
  className?: string;
}) {
  if (isChecking) return <DiscoverableMatchesNote isChecking className={className} />;
  if (!discoverableMatches?.datasets.length) return null;
  return (
    <div className={cn("grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-3", className)}>
      {discoverableMatches.datasets.map((dataset) => (
        <DiscoverableMatchTile key={dataset.datasetId} datasetName={dataset.datasetName} noun={noun} />
      ))}
    </div>
  );
}
