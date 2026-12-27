import { cn } from "@/lib/utils";

/** The logo's beam as a progress line: filled to `value` (0 to 1), or light passing along it while that isn't known. */
export function ProgressBeam({ value, label, className }: { value?: number; label?: string; className?: string }) {
  const isKnown = value !== undefined;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={isKnown ? Math.round(value * 100) : undefined}
      className={cn("relative h-0.5 overflow-x-clip bg-primary/15", className)}
    >
      <div
        className={cn(
          "absolute inset-y-0 left-0 rounded-full bg-linear-to-r from-primary/20 via-primary to-glow-from shadow-[0_0_12px_0_var(--primary)]",
          isKnown ? "transition-[width] duration-700 ease-out" : "w-1/3 animate-beam from-transparent"
        )}
        style={isKnown ? { width: `${value * 100}%` } : undefined}
      />
    </div>
  );
}
