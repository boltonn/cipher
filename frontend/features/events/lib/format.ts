import type { CipherEvent, DatePrecision } from "@/features/events/types";
import { format, parse } from "date-fns";

/** Whether an event's start/end carry only a calendar date (stored as midnight UTC, so never shifted to local). */
export const isDateOnly = (event: Pick<CipherEvent, "isAllDay" | "datePrecision">) =>
  event.isAllDay || event.datePrecision !== "exact";

/** The moment to show: a date-only value as that calendar day, a timed one in local time. */
export function eventDate(iso: string, dateOnly: boolean): Date {
  return dateOnly ? parse(iso.slice(0, 10), "yyyy-MM-dd", new Date()) : new Date(iso);
}

/** Form values (`yyyy-MM-dd` date, `HH:mm` time or empty) for a stored start or end. */
export function toDateTimeInputs(iso: string | null | undefined, dateOnly: boolean): { date: string; time: string } {
  if (!iso) return { date: "", time: "" };
  if (dateOnly) return { date: iso.slice(0, 10), time: "" };
  const d = new Date(iso);
  return { date: format(d, "yyyy-MM-dd"), time: format(d, "HH:mm") };
}

/** Precision for a typed start: a clock time makes it exact; a bare date keeps a coarser stored precision. */
export function precisionFor(time: string, isAllDay: boolean, previous: DatePrecision = "exact"): DatePrecision {
  if (time && !isAllDay) return "exact";
  return previous === "exact" ? "day" : previous;
}

/** Human date for one event, honouring `datePrecision` and `isAllDay`. */
export function formatEventStart(event: CipherEvent): string {
  const d = eventDate(event.dateStart, isDateOnly(event));
  switch (event.datePrecision) {
    case "year":
      return format(d, "yyyy");
    case "month":
      return format(d, "MMM yyyy");
    case "day":
    case "approximate":
      return format(d, "EEE, MMM d, yyyy");
    default:
      return event.isAllDay ? format(d, "EEE, MMM d, yyyy") : format(d, "EEE, MMM d, yyyy · h:mm a");
  }
}

/** Compact time for a calendar chip: `9:30a`, `all day`, or `~` for fuzzy dates. */
export function formatChipTime(event: CipherEvent): string {
  if (event.datePrecision === "month" || event.datePrecision === "year") return "~";
  if (event.isAllDay || event.datePrecision === "day") return "all day";
  return format(eventDate(event.dateStart, false), "h:mmaaaaa'm'").replace("am", "a").replace("pm", "p");
}

export function formatDateRange(event: CipherEvent): string | null {
  if (!event.dateEnd) return null;
  const start = eventDate(event.dateStart, isDateOnly(event));
  const end = eventDate(event.dateEnd, isDateOnly(event));
  const sameDay = start.toDateString() === end.toDateString();
  if (event.isAllDay || event.datePrecision !== "exact") {
    return sameDay ? null : `${format(start, "MMM d")} – ${format(end, "MMM d, yyyy")}`;
  }
  return sameDay
    ? `${format(start, "h:mm a")} – ${format(end, "h:mm a")}`
    : `${format(start, "MMM d, h:mm a")} – ${format(end, "MMM d, h:mm a")}`;
}

/** One ISO instant from a picked date and an `HH:mm` time (local); midnight UTC when all day or no time. */
export function combineDateTime(dateIso: string, time: string, isAllDay: boolean): string | null {
  if (!dateIso) return null;
  const datePart = dateIso.slice(0, 10);
  if (isAllDay || !time) return `${datePart}T00:00:00.000Z`;
  const d = new Date(`${datePart}T${time}`);
  return Number.isNaN(d.getTime()) ? `${datePart}T00:00:00.000Z` : d.toISOString();
}
