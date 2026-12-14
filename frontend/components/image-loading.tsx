import { Loader2 } from "lucide-react";
import { useState } from "react";

/** Whether `src` has finished loading; keyed by src, so switching images shows loading again without an effect. */
export function useImageLoaded(src: string | undefined) {
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  return { isLoaded: !!src && loadedSrc === src, onLoad: () => setLoadedSrc(src ?? null) };
}

/** A small "Loading image…" pill centered over an image area, so a slow photo never reads as an empty panel. */
export function ImageLoading() {
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
      <span className="flex items-center gap-2 rounded-full border border-border bg-background/80 px-3 py-1.5 text-xs text-muted-foreground backdrop-blur">
        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading image…
      </span>
    </div>
  );
}
