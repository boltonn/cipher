import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export interface EntityCount {
  /** Plural noun, lower case: "faces". */
  label: string;
  /** Singular noun, for a count of 1: "face". */
  one: string;
  /** `undefined` while its query is still out. */
  value: number | undefined;
  /** The section the count jumps to, e.g. `#selectors`. */
  href: string;
}

/** Sum of an entity profile's per-source mention counts; `undefined` until the profile is in. */
export function mentionTotal(mentionCounts: Record<string, number | undefined> | undefined) {
  return mentionCounts && Object.values(mentionCounts).reduce<number>((sum, n) => sum + (n ?? 0), 0);
}

/** A dossier's counts on one quiet line under its name ("152 faces  13 selectors"), each a jump to its section. */
export function EntityCounts({ counts, className }: { counts: EntityCount[]; className?: string }) {
  return (
    <nav aria-label="Counts" className={cn("flex flex-wrap items-center gap-x-4 gap-y-1 text-sm", className)}>
      {counts.map(({ label, one, value, href }) => (
        <a key={label} href={href} className="group inline-flex items-baseline gap-1 text-muted-foreground">
          {value === undefined ? (
            <Skeleton className="h-3.5 w-8 self-center" />
          ) : (
            <span className="font-semibold tabular-nums text-foreground group-hover:text-primary">
              {value.toLocaleString()}
            </span>
          )}
          <span className="group-hover:text-foreground">{value === 1 ? one : label}</span>
        </a>
      ))}
    </nav>
  );
}
