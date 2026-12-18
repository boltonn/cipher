"use client";

import { Lock } from "lucide-react";
import { useSyncExternalStore } from "react";
import type Sigma from "sigma";

/**
 * Dashed stand-ins beside a node for its connections in datasets the reader can't open: one per
 * dataset, names only. An overlay, not graph nodes, so they can't be expanded, selected or put on a path.
 */
export function RestrictedConnectionsPills({
  sigma,
  nodeId,
  labels,
}: {
  sigma: Sigma;
  nodeId: string;
  labels: string[];
}) {
  // "x,y" in viewport pixels just right of the node, re-read after every frame sigma draws.
  const position = useSyncExternalStore(
    (onChange) => {
      sigma.on("afterRender", onChange);
      return () => {
        sigma.off("afterRender", onChange);
      };
    },
    () => {
      const node = sigma.getNodeDisplayData(nodeId);
      if (!node || node.hidden) return "";
      const point = sigma.framedGraphToViewport(node);
      return `${Math.round(point.x + node.size + 10)},${Math.round(point.y)}`;
    },
    () => ""
  );
  if (!position) return null;
  const [left, top] = position.split(",").map(Number);
  return (
    <div className="pointer-events-none absolute flex -translate-y-1/2 flex-col gap-1" style={{ left, top }}>
      {labels.map((label) => (
        <span
          key={label}
          className="flex items-center gap-1.5 whitespace-nowrap rounded-full border border-dashed border-border bg-card/90 px-2.5 py-1 text-xs text-muted-foreground backdrop-blur-sm"
        >
          <Lock size={11} aria-hidden />
          {label}
        </span>
      ))}
    </div>
  );
}
