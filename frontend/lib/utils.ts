import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Readable label for an API vocabulary value: "socialHandle" / "social_handle" -> "social handle" */
export function humanize(value: string): string {
  return value.replace(/_/g, " ").replace(/([a-z0-9])([A-Z])/g, (_, a: string, b: string) => `${a} ${b.toLowerCase()}`);
}

/** A calendar date (`yyyy-MM-dd`, e.g. a date of birth) in the reader's locale, never moved a day by time zone */
export function formatCalendarDate(value: string): string {
  return new Date(`${value.slice(0, 10)}T00:00:00Z`).toLocaleDateString(undefined, { timeZone: "UTC" });
}

/** Human-readable file size, e.g. formatBytes(957466189) -> "913.1 MB"; at most three digits, so 1005 KB is "1.0 MB". */
export function formatBytes(bytes: number, decimals = 1): string {
  if (bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let [value, exponent] = [bytes, 0];
  while (value >= 1000 && exponent < units.length - 1) {
    value /= 1024;
    exponent += 1;
  }
  return `${value.toFixed(exponent === 0 ? 0 : decimals)} ${units[exponent]}`;
}

/** Compact rounded count, e.g. formatCompactNumber(957466189) -> "957.5M" */
export function formatCompactNumber(value: number): string {
  return new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}
