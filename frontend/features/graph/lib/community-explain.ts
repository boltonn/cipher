import type { GraphOverview, OverviewNode } from "@/features/graph/types";

/**
 * Plain explanations of graph-analytics' communities, computed from the stored overview:
 * how inward-looking a community is, its strongest ties, its bridges out, and for one node,
 * how much of its email goes to each community. Direct-email weights only (what is drawn).
 */

export interface Tie {
  a: OverviewNode;
  b: OverviewNode;
  weight: number;
}

export interface Bridge {
  node: OverviewNode;
  /** email weight to other communities */
  outside: number;
  /** the other communities it reaches, heaviest first */
  to: { community: number; weight: number }[];
}

export interface CommunityExplanation {
  /** share of members' email that stays inside, 0..1 */
  cohesion: number;
  internal: number;
  external: number;
  ties: Tie[];
  bridges: Bridge[];
  neighbours: { community: number; weight: number }[];
}

const TOP = 5;

const sorted = (weights: Map<number, number>) =>
  [...weights.entries()]
    .map(([community, weight]) => ({ community, weight }))
    .toSorted((x, y) => y.weight - x.weight);

export function explainCommunity(
  overview: GraphOverview,
  community: number
): CommunityExplanation {
  const byId = new Map(overview.nodes.map((n) => [n.id, n]));
  let internal = 0;
  let external = 0;
  const pairs = new Map<string, Tie>();
  const outside = new Map<string, Map<number, number>>();
  const neighbours = new Map<number, number>();
  for (const edge of overview.edges) {
    const a = byId.get(edge.srcId);
    const b = byId.get(edge.dstId);
    if (!a || !b) continue;
    const inA = a.metrics.community === community;
    const inB = b.metrics.community === community;
    if (inA && inB) {
      internal += edge.weight;
      const key = a.id < b.id ? `${a.id}|${b.id}` : `${b.id}|${a.id}`;
      const tie = pairs.get(key) ?? { a, b, weight: 0 };
      tie.weight += edge.weight;
      pairs.set(key, tie);
    } else if (inA || inB) {
      external += edge.weight;
      const member = inA ? a : b;
      const other = inA ? b : a;
      const reach = outside.get(member.id) ?? new Map<number, number>();
      reach.set(
        other.metrics.community,
        (reach.get(other.metrics.community) ?? 0) + edge.weight
      );
      outside.set(member.id, reach);
      neighbours.set(
        other.metrics.community,
        (neighbours.get(other.metrics.community) ?? 0) + edge.weight
      );
    }
  }
  const bridges = [...outside.entries()]
    .map(([id, reach]) => ({
      node: byId.get(id) as OverviewNode,
      outside: [...reach.values()].reduce((sum, w) => sum + w, 0),
      to: sorted(reach).slice(0, 3),
    }))
    .toSorted((x, y) => y.outside - x.outside)
    .slice(0, TOP);
  return {
    cohesion: internal + external > 0 ? internal / (internal + external) : 0,
    internal,
    external,
    ties: [...pairs.values()]
      .toSorted((x, y) => y.weight - x.weight)
      .slice(0, TOP),
    bridges,
    neighbours: sorted(neighbours).slice(0, TOP),
  };
}

/** How a node's email splits across communities: why it sits where it does. */
export function nodeAffinity(
  overview: GraphOverview,
  nodeId: string
): { community: number; weight: number; share: number }[] {
  const byId = new Map(overview.nodes.map((n) => [n.id, n]));
  const weights = new Map<number, number>();
  for (const edge of overview.edges) {
    const otherId =
      edge.srcId === nodeId
        ? edge.dstId
        : edge.dstId === nodeId
          ? edge.srcId
          : null;
    const other = otherId ? byId.get(otherId) : undefined;
    if (!other) continue;
    weights.set(
      other.metrics.community,
      (weights.get(other.metrics.community) ?? 0) + edge.weight
    );
  }
  const total = [...weights.values()].reduce((sum, w) => sum + w, 0);
  return sorted(weights).map((entry) => ({
    ...entry,
    share: total > 0 ? entry.weight / total : 0,
  }));
}

export const percent = (share: number) => `${Math.round(share * 100)}%`;
