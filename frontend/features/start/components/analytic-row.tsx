"use client";

import { Button } from "@/components/ui/button";
import { metaFor } from "@/features/datasets/enrichment-steps";
import { CARD } from "@/features/start/components/start-page";
import { stepLabel } from "@/features/start/utils";
import { cn } from "@/lib/utils";
import type { IconComponent } from "@/types/common";
import { Boxes, Film, FolderSearch, Info, LayoutDashboard } from "lucide-react";

/** The steps around the analytics, which the rest of the app doesn't list. */
const OTHER_STEPS: Record<string, { Icon: IconComponent; description: string }> = {
  staging: { Icon: FolderSearch, description: "Goes through every file to see what it is." },
  entityResolution: { Icon: Boxes, description: "Joins names of the same person, organization or place." },
  remainingFiles: {
    Icon: Film,
    description: "Hashes the large files no analytic reads, such as videos, to find copies and so that they open.",
  },
  datasetProfile: { Icon: LayoutDashboard, description: "Prepares the dataset's overview page." },
};

export const stepDescription = (stepType: string) =>
  OTHER_STEPS[stepType]?.description ?? metaFor(stepType).description;

export function StepIcon({ stepType, className }: { stepType: string; className?: string }) {
  const { Icon } = OTHER_STEPS[stepType] ?? metaFor(stepType);
  return <Icon className={cn("size-4 shrink-0", className)} />;
}

/** The same columns in the heading and in every row, so that they line up all the way down. */
const COLUMNS =
  "grid grid-cols-[1rem_minmax(0,1fr)_6.5rem_4.25rem] items-center gap-x-4 px-5 @3xl:grid-cols-[1rem_13.5rem_minmax(0,1fr)_10.5rem_8.5rem_4.25rem]";
/** Left out where there is no room for every column. */
const WIDE_ONLY = "@max-3xl:hidden";

/** A list of analytics: one line each, under these headings. */
export function AnalyticList({
  label,
  lead,
  headings: [about, amount, time],
  children,
}: {
  label: string;
  /** Above the rows' own first control. */
  lead?: React.ReactNode;
  headings: [about: string, amount: string, time: string];
  children: React.ReactNode;
}) {
  return (
    <section aria-label={label} className={cn(CARD, "@container overflow-hidden")}>
      <div
        className={cn(
          COLUMNS,
          "h-11 border-b border-border/60 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase"
        )}
      >
        <span className="flex">{lead}</span>
        <span>Analytic</span>
        <span className={WIDE_ONLY}>{about}</span>
        <span className={cn(WIDE_ONLY, "text-right")}>{amount}</span>
        <span className="text-right">{time}</span>
      </div>
      <ul className="divide-y divide-border/40">{children}</ul>
    </section>
  );
}

/** One analytic of the list. */
export function AnalyticRow({
  type,
  lead,
  about,
  amount,
  time,
  actions,
  onInfo,
  isOn = true,
  isLive = false,
  onToggle,
  children,
}: {
  type: string;
  /** Its checkbox or status. */
  lead: React.ReactNode;
  about: React.ReactNode;
  amount?: React.ReactNode;
  time: React.ReactNode;
  /** Buttons before the one that tells more about it. */
  actions?: React.ReactNode;
  onInfo?: () => void;
  isOn?: boolean;
  isLive?: boolean;
  /** For a click anywhere on the row that isn't on one of its own controls. */
  onToggle?: () => void;
  /** Opens below the row. */
  children?: React.ReactNode;
}) {
  return (
    <li>
      <div
        className={cn(
          COLUMNS,
          "relative h-12 text-sm",
          onToggle && "transition-colors hover:bg-foreground/[0.04]",
          isLive && "bg-primary/[0.08]"
        )}
      >
        {onToggle && <button type="button" tabIndex={-1} aria-hidden className="absolute inset-0" onClick={onToggle} />}
        <span className="relative flex justify-center">{lead}</span>
        <span className="pointer-events-none flex min-w-0 items-center gap-3">
          <StepIcon stepType={type} className={isOn ? "text-primary" : "text-muted-foreground/60"} />
          <span className={cn("truncate font-medium", isOn ? "text-foreground" : "text-muted-foreground")}>
            {stepLabel(type)}
          </span>
        </span>
        <span className={cn(WIDE_ONLY, "pointer-events-none min-w-0 truncate text-muted-foreground")}>{about}</span>
        <span className={cn(WIDE_ONLY, "pointer-events-none truncate text-right text-muted-foreground tabular-nums")}>
          {amount}
        </span>
        <span
          className={cn(
            "pointer-events-none truncate text-right tabular-nums",
            isOn ? "text-foreground" : "text-muted-foreground"
          )}
        >
          {time}
        </span>
        <span className="relative -mr-2 flex justify-end gap-0.5">
          {actions}
          {onInfo && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`About ${stepLabel(type)}`}
              title="What it does"
              onClick={onInfo}
              className="text-muted-foreground"
            >
              <Info className="size-4" />
            </Button>
          )}
        </span>
      </div>
      {children}
    </li>
  );
}
