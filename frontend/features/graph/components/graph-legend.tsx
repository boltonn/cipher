"use client";

import type { GraphNodeType } from "@/features/entities/types";
import type Graph from "graphology";

const MAX_COMMUNITIES = 8;

interface CommunityLegendProps {
  graph: Graph;
  /** nodes hidden manually or by the time window; left out of the counts */
  hiddenIds: ReadonlySet<string>;
  timeHiddenIds: ReadonlySet<string>;
  /** the kinds of node drawn (empty = none) */
  visibleTypes: GraphNodeType[];
}

/** Colour key when colouring by community: each named after its best-connected member. */
export function CommunityLegend({
  graph,
  hiddenIds,
  timeHiddenIds,
  visibleTypes,
}: CommunityLegendProps) {
  const hidden = (node: string) =>
    hiddenIds.has(node) || timeHiddenIds.has(node);

  // Community mode: name each cluster after its best-connected member.
  const communities = new Map<
    number,
    { color: string; count: number; lead: string; leadDegree: number }
  >();
  graph.forEachNode((node, attrs) => {
    if (
      hidden(node) ||
      !visibleTypes.includes(attrs.entityType as GraphNodeType)
    )
      return;
    const id = (attrs.community as number) ?? 0;
    const degree = graph.degree(node);
    const entry = communities.get(id) ?? {
      color: attrs.communityColor as string,
      count: 0,
      lead: "",
      leadDegree: -1,
    };
    entry.count += 1;
    if (degree > entry.leadDegree) {
      entry.lead = String(attrs.label ?? node);
      entry.leadDegree = degree;
    }
    communities.set(id, entry);
  });
  const ranked = [...communities.values()].toSorted(
    (a, b) => b.count - a.count
  );

  return (
    <LegendShell>
      {ranked.slice(0, MAX_COMMUNITIES).map((c) => (
        <div key={c.lead} className="flex items-center gap-2 px-1 py-0.5">
          <Dot color={c.color} />
          <span className="flex-1 truncate">{c.lead}</span>
          <span className="font-mono text-muted-foreground">{c.count}</span>
        </div>
      ))}
      {ranked.length > MAX_COMMUNITIES && (
        <p className="px-1 text-muted-foreground">
          +{ranked.length - MAX_COMMUNITIES} smaller
        </p>
      )}
    </LegendShell>
  );
}

function LegendShell({ children }: { children: React.ReactNode }) {
  return <div className="text-[11px] text-foreground">{children}</div>;
}

function Dot({ color }: { color: string }) {
  return (
    <span
      className="h-2.5 w-2.5 shrink-0 rounded-full"
      style={{ backgroundColor: color }}
    />
  );
}
