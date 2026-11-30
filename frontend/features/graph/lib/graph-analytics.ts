import louvain from "graphology-communities-louvain";
import pagerank from "graphology-metrics/centrality/pagerank";
import type Graph from "graphology";

/**
 * Client-side graph metrics run once per rebuild. Writes two node attributes the
 * canvas reads without another pass:
 *  - `pagerank`  -- weighted importance, drives the "size by importance" mode
 *  - `community` / `communityColor` -- Louvain cluster, drives "colour by cluster"
 */

export const COMMUNITY_COLORS = [
  "#38bdf8",
  "#a78bfa",
  "#2dd4bf",
  "#f472b6",
  "#fbbf24",
  "#4ade80",
  "#fb7185",
  "#c084fc",
  "#22d3ee",
  "#a3e635",
  "#f97316",
  "#e879f9",
];

export interface GraphAnalytics {
  communityCount: number;
  maxPagerank: number;
}

export function annotateAnalytics(graph: Graph): GraphAnalytics {
  if (graph.order === 0) return { communityCount: 0, maxPagerank: 0 };

  let maxPagerank = 0;
  try {
    pagerank.assign(graph, { getEdgeWeight: "weight" });
    graph.forEachNode((_n, attrs) => {
      maxPagerank = Math.max(maxPagerank, (attrs.pagerank as number) ?? 0);
    });
  } catch {
    graph.forEachNode((n) => graph.setNodeAttribute(n, "pagerank", 0));
  }

  const communities = new Set<number>();
  if (graph.size > 0) {
    const map = louvain(graph, { getEdgeWeight: "weight" });
    graph.forEachNode((n) => {
      const c = map[n] ?? 0;
      communities.add(c);
      graph.setNodeAttribute(n, "community", c);
      graph.setNodeAttribute(
        n,
        "communityColor",
        COMMUNITY_COLORS[c % COMMUNITY_COLORS.length]
      );
    });
  } else {
    graph.forEachNode((n) => {
      graph.setNodeAttribute(n, "community", 0);
      graph.setNodeAttribute(n, "communityColor", COMMUNITY_COLORS[0]);
    });
  }

  return { communityCount: communities.size, maxPagerank };
}

/**
 * Ordered node ids of the shortest path between two nodes, or null if none.
 * Edge direction is ignored (BFS over in + out neighbours): "A emailed B" and
 * "C has selector B" still connect A to C, whichever endpoint is picked first.
 */
export function shortestPath(
  graph: Graph,
  source: string,
  target: string
): string[] | null {
  if (source === target) return null;
  if (!graph.hasNode(source) || !graph.hasNode(target)) return null;
  const cameFrom = new Map<string, string | null>([[source, null]]);
  const queue = [source];
  for (let i = 0; i < queue.length && !cameFrom.has(target); i += 1) {
    graph.forEachNeighbor(queue[i], (next) => {
      if (cameFrom.has(next)) return;
      cameFrom.set(next, queue[i]);
      queue.push(next);
    });
  }
  if (!cameFrom.has(target)) return null;
  const path: string[] = [];
  for (
    let at: string | null = target;
    at != null;
    at = cameFrom.get(at) ?? null
  ) {
    path.unshift(at);
  }
  return path;
}

/** `"a b"` keys for every consecutive pair in a path, both directions. */
export function pathEdgeKeys(path: readonly string[]): Set<string> {
  const keys = new Set<string>();
  for (let i = 0; i < path.length - 1; i += 1) {
    keys.add(`${path[i]} ${path[i + 1]}`);
    keys.add(`${path[i + 1]} ${path[i]}`);
  }
  return keys;
}
