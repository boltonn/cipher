import { GRAPH_NODE_TYPE_META } from "@/features/entities/components/entity-type-meta";
import type {
  BuiltNetwork,
  EdgeRelationship,
} from "@/features/graph/lib/build-network";
import { resolveColor } from "@/features/graph/lib/canvas-helpers";
import { COMMUNITY_COLORS } from "@/features/graph/lib/graph-analytics";
import {
  guessSelectorType,
  nodeGlyphUrl,
} from "@/features/graph/lib/node-glyphs";
import type { GraphOverview } from "@/features/graph/types";
import Graph from "graphology";

/** Server positions are in [-1, 1]; spread them to the scale sigma's camera and labels are tuned for. */
const POSITION_SCALE = 1000;
const NODE_MIN = 3;
const NODE_MAX = 20;
const EDGE_BASE = 0.6;
const EDGE_EXTRA = 3;
/** Outlier score at or above which a node counts as an outlier (ringed in the annotation colour). */
export const OUTLIER_SCORE = 0.8;

export const communityColor = (community: number) =>
  COMMUNITY_COLORS[community % COMMUNITY_COLORS.length];

/**
 * The whole-dataset graph with the positions, communities and PageRank `graph-analytics`
 * stored -- no layout or metrics run in the browser, so it opens at full size at once.
 * Attributes match {@link buildNetwork}'s, so `NetworkCanvas` draws it unchanged.
 */
export function buildOverviewNetwork(overview: GraphOverview): BuiltNetwork {
  const graph = new Graph({ multi: false, type: "directed" });
  const maxPagerank = Math.max(
    0,
    ...overview.nodes.map((n) => n.metrics.pagerank)
  );
  const maxDegree = Math.max(
    1,
    ...overview.nodes.map((n) => n.metrics.degreeIn + n.metrics.degreeOut)
  );
  const annotation = resolveColor("--annotation", "#f59e0b");

  overview.nodes.forEach((node) => {
    const m = node.metrics;
    const selectorType =
      node.entityType === "selector"
        ? (node.selectorType ?? guessSelectorType(node.displayName))
        : null;
    const byImportance =
      NODE_MIN +
      Math.sqrt(maxPagerank > 0 ? m.pagerank / maxPagerank : 0) *
        (NODE_MAX - NODE_MIN);
    const byDegree =
      NODE_MIN +
      Math.sqrt((m.degreeIn + m.degreeOut) / maxDegree) * (NODE_MAX - NODE_MIN);
    graph.addNode(node.id, {
      label: node.displayName,
      entityType: node.entityType,
      type: "entity",
      selectorType,
      image: nodeGlyphUrl(node.entityType, selectorType),
      color: GRAPH_NODE_TYPE_META[node.entityType].color,
      x: m.x * POSITION_SCALE,
      y: m.y * POSITION_SCALE,
      size: byImportance,
      sizeByDegree: byDegree,
      sizeByImportance: byImportance,
      pagerank: m.pagerank,
      community: m.community,
      communityColor: communityColor(m.community),
      isVerified: node.isVerified,
      ...(m.anomalyScore >= OUTLIER_SCORE && { ringColor: annotation }),
      isSeed: false,
      isExpanded: false,
      metrics: m,
    });
  });

  const maxWeight = Math.max(1, ...overview.edges.map((e) => e.weight));
  overview.edges.forEach((edge) => {
    if (!graph.hasNode(edge.srcId) || !graph.hasNode(edge.dstId)) return;
    const relationship: EdgeRelationship = {
      relationshipType: "emailed",
      directed: true,
      weight: edge.weight,
      source: "selectorInference",
      attributes: {},
      dateStart: null,
      dateEnd: null,
    };
    graph.addEdge(edge.srcId, edge.dstId, {
      label: `Emailed · ${edge.weight.toLocaleString()}`,
      relationships: [relationship],
      relationshipType: "emailed",
      dateStart: null,
      dateEnd: null,
      srcName: graph.getNodeAttribute(edge.srcId, "label"),
      dstName: graph.getNodeAttribute(edge.dstId, "label"),
      weight: edge.weight,
      type: graph.hasDirectedEdge(edge.dstId, edge.srcId)
        ? "curved"
        : "straight",
      curvature: 0.25,
      size: EDGE_BASE + Math.sqrt(edge.weight / maxWeight) * EDGE_EXTRA,
    });
  });
  // the reverse of a reciprocal pair is added first sometimes; curve both ends
  graph.forEachEdge((edge, _attrs, src, dst) => {
    if (graph.hasDirectedEdge(dst, src))
      graph.setEdgeAttribute(edge, "type", "curved");
  });

  return {
    graph,
    nodeCount: graph.order,
    edgeCount: graph.size,
    communityCount: overview.communities.length,
  };
}
