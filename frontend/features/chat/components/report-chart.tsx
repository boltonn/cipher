"use client";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { CopyIcon, DownloadIcon, TableIcon } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { chartPng, download, fileSlug, standaloneSvg } from "../lib/chart-export";

export interface ChartRow {
  label: string;
  value: number;
}

export interface ReportChartProps {
  title: string;
  /** What was counted over: people, dates, datasets. Part of the image, so it travels into a report. */
  scope: string;
  /** `time`: one bar per period, left to right. `ranking`: one bar per name, largest first. */
  kind: "time" | "ranking";
  rows: ChartRow[];
  /** What a value counts, e.g. "emails". */
  unit: string;
}

const WIDTH = 720;
const HEAD = 64;
const FOOT = 30;
const PAD = 20;
const GAP = 2;
const RADIUS = 4;

/** A round axis maximum and its step: 1, 2 or 5 times a power of ten, at most four steps. */
function niceScale(max: number): { top: number; step: number } {
  if (max <= 0) return { top: 1, step: 1 };
  const magnitude = 10 ** Math.floor(Math.log10(max));
  const step = [1, 2, 5, 10].map((f) => f * magnitude).find((s) => max / s <= 4) ?? 10 * magnitude;
  const roundStep = Math.max(1, step);
  return { top: Math.ceil(max / roundStep) * roundStep, step: roundStep };
}

/** A bar with its data end rounded and its baseline end square. */
function barPath(x: number, y: number, width: number, height: number, horizontal: boolean): string {
  const r = Math.min(RADIUS, (horizontal ? height : width) / 2, horizontal ? width : height);
  if (horizontal) {
    return `M${x},${y} h${width - r} a${r},${r} 0 0 1 ${r},${r} v${height - 2 * r} a${r},${r} 0 0 1 ${-r},${r} h${-(width - r)} Z`;
  }
  return `M${x},${y + height} v${-(height - r)} a${r},${r} 0 0 1 ${r},${-r} h${width - 2 * r} a${r},${r} 0 0 1 ${r},${r} v${height - r} Z`;
}

const format = (value: number) => value.toLocaleString();

/**
 * A chart the agent drew from a tool's counts (the backend computes every number), made to be copied into
 * a report: the title and scope are part of the image, and it copies as PNG or downloads as PNG / SVG.
 */
export function ReportChart({ title, scope, kind, rows, unit }: ReportChartProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [hovered, setHovered] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  const { top, step } = niceScale(Math.max(...rows.map((row) => row.value), 0));

  const ranking = kind === "ranking";
  const plotHeight = ranking ? rows.length * 26 : 220;
  const height = HEAD + plotHeight + (ranking ? 8 : 24) + FOOT;
  const labelWidth = ranking ? 200 : 44;
  const plotLeft = PAD + labelWidth;
  const plotRight = WIDTH - PAD - (ranking ? 56 : 0);
  const plotWidth = plotRight - plotLeft;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const band = ranking ? 26 : plotWidth / Math.max(rows.length, 1);
  const labelEvery = Math.max(1, Math.ceil(rows.length / 8));

  const copyImage = async () => {
    if (!svgRef.current) return;
    try {
      await navigator.clipboard.write([new ClipboardItem({ "image/png": chartPng(svgRef.current) })]);
      toast.success("Chart copied as an image");
    } catch {
      toast.error("Couldn't copy the image here; use Download PNG");
    }
  };
  const downloadPng = async () => svgRef.current && download(await chartPng(svgRef.current), `${fileSlug(title)}.png`);
  const downloadSvg = () =>
    svgRef.current &&
    download(new Blob([standaloneSvg(svgRef.current)], { type: "image/svg+xml" }), `${fileSlug(title)}.svg`);

  const hoveredRow = hovered === null ? null : rows[hovered];

  return (
    <figure className="my-2 overflow-hidden rounded-xl border border-border bg-card">
      <div className="relative">
        <svg
          ref={svgRef}
          xmlns="http://www.w3.org/2000/svg"
          viewBox={`0 0 ${WIDTH} ${height}`}
          className="block h-auto w-full"
          role="img"
          aria-label={`${title}. ${scope}`}
          onMouseLeave={() => setHovered(null)}
        >
          <rect width={WIDTH} height={height} fill="var(--card)" />
          <text x={PAD} y={28} fontSize={15} fontWeight={600} fill="var(--foreground)">
            {title}
          </text>
          <text x={PAD} y={47} fontSize={11.5} fill="var(--muted-foreground)">
            {scope}
          </text>

          {ranking
            ? ticks.map((tick) => {
                const x = plotLeft + (tick / top) * plotWidth;
                return (
                  <line
                    key={tick}
                    x1={x}
                    x2={x}
                    y1={HEAD}
                    y2={HEAD + plotHeight}
                    stroke="var(--border)"
                    strokeWidth={1}
                  />
                );
              })
            : ticks.map((tick) => {
                const y = HEAD + plotHeight - (tick / top) * plotHeight;
                return (
                  <g key={tick}>
                    <line x1={plotLeft} x2={plotRight} y1={y} y2={y} stroke="var(--border)" strokeWidth={1} />
                    <text x={plotLeft - 8} y={y + 3.5} fontSize={10.5} textAnchor="end" fill="var(--muted-foreground)">
                      {format(tick)}
                    </text>
                  </g>
                );
              })}

          {rows.map((row, i) => {
            const active = hovered === null || hovered === i;
            if (ranking) {
              const y = HEAD + i * band + 5;
              const barWidth = Math.max((row.value / top) * plotWidth, 1);
              return (
                <g key={`${row.label}-${i}`} onMouseEnter={() => setHovered(i)}>
                  <rect x={PAD} y={HEAD + i * band} width={WIDTH - 2 * PAD} height={band} fill="transparent" />
                  <text x={plotLeft - 10} y={y + 12} fontSize={11.5} textAnchor="end" fill="var(--foreground)">
                    {row.label.length > 30 ? `${row.label.slice(0, 29)}…` : row.label}
                  </text>
                  <path
                    d={barPath(plotLeft, y, barWidth, band - 10, true)}
                    fill="var(--primary)"
                    fillOpacity={active ? 1 : 0.45}
                  />
                  <text x={plotLeft + barWidth + 6} y={y + 12} fontSize={11} fill="var(--muted-foreground)">
                    {format(row.value)}
                  </text>
                </g>
              );
            }
            const barHeight = (row.value / top) * plotHeight;
            const x = plotLeft + i * band + GAP / 2;
            const barWidth = Math.max(band - GAP, 1);
            return (
              <g key={`${row.label}-${i}`} onMouseEnter={() => setHovered(i)}>
                <rect x={plotLeft + i * band} y={HEAD} width={band} height={plotHeight} fill="transparent" />
                {row.value > 0 && (
                  <path
                    d={barPath(x, HEAD + plotHeight - barHeight, barWidth, barHeight, false)}
                    fill="var(--primary)"
                    fillOpacity={active ? 1 : 0.45}
                  />
                )}
                {i % labelEvery === 0 && (
                  <text
                    x={plotLeft + i * band + band / 2}
                    y={HEAD + plotHeight + 16}
                    fontSize={10.5}
                    textAnchor="middle"
                    fill="var(--muted-foreground)"
                  >
                    {row.label}
                  </text>
                )}
              </g>
            );
          })}
          {!ranking && (
            <line
              x1={plotLeft}
              x2={plotRight}
              y1={HEAD + plotHeight}
              y2={HEAD + plotHeight}
              stroke="var(--muted-foreground)"
              strokeOpacity={0.5}
            />
          )}

          <text x={PAD} y={height - 12} fontSize={10.5} fill="var(--muted-foreground)">
            {`${format(total)} ${unit} ${ranking ? `across these ${rows.length}` : "in total"} · counted by CIPHER from the data`}
          </text>
        </svg>

        {hoveredRow && (
          <div
            className="pointer-events-none absolute top-14 right-4 rounded-md border border-border bg-popover px-2.5 py-1.5 text-xs shadow-md"
            role="status"
          >
            <span className="text-muted-foreground">{hoveredRow.label}</span>
            <span className="ml-2 font-medium tabular-nums text-foreground">
              {format(hoveredRow.value)} {unit}
            </span>
          </div>
        )}
      </div>

      {showTable && (
        <div className="max-h-64 overflow-auto border-t border-border">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-card text-muted-foreground">
              <tr>
                <th className="px-4 py-1.5 text-left font-medium">{ranking ? "Name" : "Period"}</th>
                <th className="px-4 py-1.5 text-right font-medium capitalize">{unit}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={`${row.label}-${i}`} className="border-t border-border/60">
                  <td className="px-4 py-1">{row.label}</td>
                  <td className="px-4 py-1 text-right tabular-nums">{format(row.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <figcaption className="flex items-center gap-1 border-t border-border px-2 py-1">
        <Button variant="ghost" size="sm" className="h-7 gap-1.5 text-xs text-muted-foreground" onClick={copyImage}>
          <CopyIcon className="size-3.5" /> Copy image
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1.5 text-xs text-muted-foreground" onClick={downloadPng}>
          <DownloadIcon className="size-3.5" /> PNG
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1.5 text-xs text-muted-foreground" onClick={downloadSvg}>
          <DownloadIcon className="size-3.5" /> SVG
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-pressed={showTable}
          className={cn("ml-auto h-7 gap-1.5 text-xs text-muted-foreground", showTable && "text-foreground")}
          onClick={() => setShowTable(!showTable)}
        >
          <TableIcon className="size-3.5" /> Table
        </Button>
      </figcaption>
    </figure>
  );
}
