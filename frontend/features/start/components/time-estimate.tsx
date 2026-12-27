"use client";

import type { EnrichmentConfig, EnrichmentEstimate } from "@/features/datasets/request-types";
import { useStartView } from "@/features/start/store";
import { finishTime, stepLabel, timeText, totalTime } from "@/features/start/utils";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";

const names = (estimates: EnrichmentEstimate[]) => estimates.map((it) => stepLabel(it.enrichmentType)).join(", ");

/** The time these analytics take, and beside it what could make that wrong. */
export function TimeEstimate({
  estimates,
  config,
  hasSelected,
  dateGenerated,
  isAnyVarying,
  hasAttachments,
  withoutScans,
}: {
  estimates: EnrichmentEstimate[];
  config: EnrichmentConfig;
  hasSelected: boolean;
  dateGenerated: string;
  /** Some of them are marked Varies in the list. */
  isAnyVarying: boolean;
  /** The files attached to emails are still to be found, and add to the time. */
  hasAttachments: boolean;
  /** The scanned pages and images whose text is left out, as OCR isn't chosen. */
  withoutScans?: string;
}) {
  const openStep = useStartView((state) => state.openStep);
  const { low, high, isKnown, assumed, untimed } = totalTime(estimates, config);
  const uncounted = [isAnyVarying && "what is marked Varies", hasAttachments && "files attached to emails"]
    .filter(Boolean)
    .join(" and ");
  const isElsewhere = estimates.some((it) => !it.isThisComputer);

  return (
    <div className="mr-auto flex min-w-0 flex-1 basis-96 items-center gap-7">
      <div className="shrink-0">
        <p className="text-xs text-muted-foreground">Estimated time</p>
        <p className="mt-0.5 text-xl leading-7 font-semibold tracking-tight text-foreground tabular-nums">
          {!hasSelected ? "Nothing selected" : isKnown ? timeText(low, high) : "Not known yet"}
        </p>
        {isKnown && (
          <p className="text-xs text-muted-foreground tabular-nums">Done by about {finishTime(dateGenerated, high)}</p>
        )}
      </div>
      <ul className="min-w-0 flex-1 space-y-0.5 border-l border-border pl-7 text-xs leading-relaxed text-muted-foreground empty:hidden">
        {isKnown && isElsewhere && (
          <li className="flex gap-2 text-warning">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
            <span>
              From another computer&apos;s speed, so it can be far off. The{" "}
              <Link href="/" className="font-medium underline" onClick={() => openStep("check")}>
                system check
              </Link>{" "}
              times this one.
            </span>
          </li>
        )}
        {isKnown && high > low * 1.25 && <li>The longer time counts every file that might need work.</li>}
        {isKnown && uncounted && (
          <li className="first-letter:uppercase">
            {uncounted} can add to it: how much there is to read isn&apos;t known yet.
          </li>
        )}
        {isKnown && untimed.length > 0 && <li>Leaves out what is marked Not timed yet.</li>}
        {hasSelected && !isKnown && (
          <li>
            {untimed.length
              ? "Nothing has been timed on this computer. Run the system check to see times, or go ahead without."
              : "It depends on how much there is to find."}
          </li>
        )}
        {assumed.length > 0 && <li>Uses your own guess for {names(assumed)}.</li>}
        {withoutScans && <li>OCR is off, so text in scans is left out: {withoutScans}.</li>}
      </ul>
    </div>
  );
}
