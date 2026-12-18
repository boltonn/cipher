"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { featureMeta } from "@/features/entities/lib/resolution-features";
import type { ResolutionFeature } from "@/features/entities/types";
import { cn } from "@/lib/utils";
import Link from "next/link";
import type { ComponentProps } from "react";

/** Chip colours: amber for a signal the model scored, red for a conflict that vetoes the match. */
export function featureChipClass(conflict = false) {
  return cn(
    "rounded-full border px-1.5 py-0.5 text-[11px]",
    conflict
      ? "border-destructive/40 bg-destructive/10 text-destructive"
      : "border-annotation/30 bg-annotation/10 text-annotation"
  );
}

/** The chip itself: a link to the first evidence file when the signal has one (opens in a new tab). */
function ChipFace({ fileId, className, ...props }: { fileId?: string } & ComponentProps<"span">) {
  if (!fileId) return <span className={className} {...props} />;
  return (
    <Link
      href={`/files/${fileId}`}
      target="_blank"
      className={cn(className, "hover:underline")}
      {...(props as Omit<ComponentProps<typeof Link>, "href">)}
    />
  );
}

/** One "why" chip on a resolution / merge candidate, with a plain-language tooltip. */
export function FeatureChip({ feature }: { feature: ResolutionFeature }) {
  const conflict = feature.level === "conflict";
  const meta = featureMeta(feature.name);
  const sign = feature.contribution > 0 ? "+" : "";

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <ChipFace fileId={feature.fileIds?.[0]} className={featureChipClass(conflict)}>
          {meta.label}
          {feature.contribution !== 0 && (
            <span className="ml-1 tabular-nums opacity-70">
              {sign}
              {feature.contribution.toFixed(1)}
            </span>
          )}
        </ChipFace>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs flex-col items-start gap-1">
        <span className="font-medium capitalize">{meta.label}</span>
        {meta.blurb && <span className="opacity-90">{meta.blurb}</span>}
        {feature.detail && <span className="opacity-70">This match: {feature.detail}</span>}
        {!!feature.fileIds?.length && <span className="opacity-70">Click to open the email it came from.</span>}
        <span className="opacity-70">
          {conflict
            ? feature.contribution === 0
              ? "Conflict, but not ruled out — kept for you to decide."
              : "Conflict — vetoes this match."
            : `Contributes ${sign}${feature.contribution.toFixed(1)} to the score (log-odds).`}
        </span>
      </TooltipContent>
    </Tooltip>
  );
}
