import type { ReportChartProps } from "../components/report-chart";

interface ChartCaption {
  title: string;
  scope: string;
  kind: "time" | "ranking";
  unit: string;
}

const isCaption = (value: unknown): value is ChartCaption =>
  typeof value === "object" && value !== null && "title" in value && "kind" in value;

const PERIOD_LABEL: Record<number, Intl.DateTimeFormatOptions> = {
  7: { month: "short", year: "2-digit" },
  10: { month: "short", day: "numeric" },
};

/** "2015-04" -> "Apr 15", "2015-04-05" -> "Apr 5", "2015" stays. */
function periodLabel(period: string): string {
  const options = PERIOD_LABEL[period.length];
  if (!options) return period;
  const date = new Date(`${period.length === 7 ? `${period}-01` : period}T00:00:00`);
  return Number.isNaN(date.getTime()) ? period : date.toLocaleDateString("en-US", options);
}

/** The chart a `timeline` or `search_graph` call asked for (`show_chart`), drawn from its own counts. */
export function chartFromToolOutput(output: unknown): ReportChartProps | null {
  if (typeof output !== "object" || output === null || !("chart" in output) || !isCaption(output.chart)) return null;
  const { title, scope, kind, unit } = output.chart;
  if (kind === "time" && "periods" in output && Array.isArray(output.periods)) {
    const rows = (output.periods as { period: string; count: number }[]).map((row) => ({
      label: periodLabel(row.period),
      value: row.count,
    }));
    return { title, scope, kind, unit, rows };
  }
  if (kind === "ranking" && "citations" in output && Array.isArray(output.citations)) {
    const rows = (output.citations as { displayName: string; score: number }[])
      .slice(0, 15)
      .map((row) => ({ label: row.displayName, value: row.score }));
    return { title, scope, kind, unit, rows };
  }
  return null;
}
