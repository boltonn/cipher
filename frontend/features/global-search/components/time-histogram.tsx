"use client";

import { cn } from "@/lib/utils";
import { useState } from "react";
import type { MonthCount } from "../types";

const MAX_BARS = 120;
const MAX_X_LABELS = 10;

export interface TimeBin {
  label: string;
  /** Inclusive first day, `YYYY-MM-DD`. */
  dateFrom: string;
  /** Inclusive last day, `YYYY-MM-DD`. */
  dateTo: string;
  files: number;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function lastDay(year: number, month: number) {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function pad(n: number) {
  return String(n).padStart(2, "0");
}

/** Month counts -> contiguous bins (months, quarters or years) so a long span stays ≤ `MAX_BARS` bars. */
export function binMonths(months: MonthCount[]): TimeBin[] {
  if (months.length === 0) return [];
  const counts = new Map(months.map((m) => [m.month, m.files]));
  const [firstYear, firstMonth] = months[0].month.split("-").map(Number);
  const [lastYear, lastMonth] = months[months.length - 1].month.split("-").map(Number);
  const span = (lastYear - firstYear) * 12 + (lastMonth - firstMonth) + 1;
  const size = span <= MAX_BARS ? 1 : span <= MAX_BARS * 3 ? 3 : 12;
  const startMonth = size === 12 ? 1 : size === 3 ? Math.floor((firstMonth - 1) / 3) * 3 + 1 : firstMonth;
  const bins: TimeBin[] = [];
  for (let year = firstYear, month = startMonth; year < lastYear || (year === lastYear && month <= lastMonth); ) {
    let files = 0;
    for (let i = 0; i < size; i++) {
      const y = year + Math.floor((month - 1 + i) / 12);
      const m = ((month - 1 + i) % 12) + 1;
      files += counts.get(`${y}-${pad(m)}`) ?? 0;
    }
    const endMonthIndex = month - 1 + size - 1;
    const endYear = year + Math.floor(endMonthIndex / 12);
    const endMonth = (endMonthIndex % 12) + 1;
    const label =
      size === 12 ? `${year}` : size === 3 ? `Q${Math.ceil(month / 3)} ${year}` : `${MONTHS[month - 1]} ${year}`;
    bins.push({
      label,
      dateFrom: `${year}-${pad(month)}-01`,
      dateTo: `${endYear}-${pad(endMonth)}-${pad(lastDay(endYear, endMonth))}`,
      files,
    });
    month += size;
    year += Math.floor((month - 1) / 12);
    month = ((month - 1) % 12) + 1;
  }
  return bins;
}

/** The smallest round number at or above `value` (4,000 for 3,988), whole files only. */
function roundUp(value: number) {
  const power = 10 ** Math.floor(Math.log10(Math.max(value, 1)));
  const factor = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((step) => step * power >= value) ?? 10;
  return Math.ceil(factor * power);
}

/** X-axis labels at even steps: one per year where the span covers several, else the bins' own names. */
function axisLabels(bins: TimeBin[]) {
  const all = bins.map((bin, index) => ({ index, text: bin.label, isYearStart: bin.dateFrom.slice(5, 7) === "01" }));
  const years = all
    .filter((item) => item.isYearStart)
    .map((item) => ({ ...item, text: String(yearOf(bins[item.index])) }));
  const labels = years.length >= 3 ? years : all;
  const step = Math.ceil(labels.length / MAX_X_LABELS);
  return labels.filter((_, position) => position % step === 0);
}

function yearOf(bin: TimeBin) {
  return Number(bin.dateFrom.slice(0, 4));
}

interface TimeHistogramProps {
  months: MonthCount[];
  /** Click a bar to filter to its date range. */
  onSelect?: (bin: TimeBin) => void;
  className?: string;
  /** Plot height in px. */
  height?: number;
}

/** Files over time by content date: thin bars on a light grid, with a tooltip on hover or focus. */
export function TimeHistogram({ months, onSelect, className, height = 96 }: TimeHistogramProps) {
  const bins = binMonths(months);
  const [active, setActive] = useState<number | null>(null);
  if (bins.length === 0) return null;
  const step = roundUp(Math.max(...bins.map((bin) => bin.files), 1) / 2);
  const top = step * 2;
  const center = (index: number) => ((index + 0.5) / bins.length) * 100;

  return (
    <div className={cn("flex w-full gap-2 pt-2 text-[11px] text-muted-foreground", className)}>
      <div aria-hidden className="relative w-10 shrink-0 tabular-nums" style={{ height }}>
        {[0, step, top].map((tick) => (
          <span
            key={tick}
            className="absolute right-0 translate-y-1/2 leading-none"
            style={{ bottom: `${(tick / top) * 100}%` }}
          >
            {tick.toLocaleString()}
          </span>
        ))}
      </div>
      <div className="min-w-0 flex-1">
        <div className="relative" style={{ height }} onPointerLeave={() => setActive(null)}>
          {[0, step, top].map((tick) => (
            <div
              key={tick}
              aria-hidden
              className={cn("absolute inset-x-0 border-t", tick === 0 ? "border-border" : "border-border/50")}
              style={{ bottom: `${(tick / top) * 100}%` }}
            />
          ))}
          <div className="absolute inset-0 flex">
            {bins.map((bin, index) => (
              <button
                key={bin.dateFrom}
                type="button"
                disabled={!onSelect || bin.files === 0}
                aria-label={`${bin.files.toLocaleString()} files, ${bin.label}`}
                onPointerEnter={() => setActive(bin.files > 0 ? index : null)}
                onFocus={() => setActive(index)}
                onBlur={() => setActive(null)}
                onClick={() => onSelect?.(bin)}
                className="flex h-full min-w-0 flex-1 items-end justify-center px-px outline-none"
              >
                {bin.files > 0 && (
                  <span
                    className={cn(
                      "w-full max-w-6 rounded-t-[3px] transition-colors",
                      active === index ? "bg-primary" : "bg-primary/60"
                    )}
                    style={{ height: `max(2px, ${(bin.files / top) * 100}%)` }}
                  />
                )}
              </button>
            ))}
          </div>
          {active !== null && (
            <div
              className="pointer-events-none absolute z-10 mb-1.5 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-xs shadow-md"
              style={{
                bottom: `${(bins[active].files / top) * 100}%`,
                left: `${center(active)}%`,
                transform: `translateX(-${center(active)}%)`,
              }}
            >
              <span className="font-medium text-foreground">{bins[active].files.toLocaleString()}</span>{" "}
              {bins[active].files === 1 ? "file" : "files"} · {bins[active].label}
            </div>
          )}
        </div>
        <div aria-hidden className="relative mt-1.5 h-4 tabular-nums">
          {axisLabels(bins).map(({ index, text }) => (
            <span
              key={index}
              className="absolute -translate-x-1/2 whitespace-nowrap"
              style={{ left: `${center(index)}%` }}
            >
              {text}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
