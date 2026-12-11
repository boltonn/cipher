import { GRAPH_NODE_TYPE_META } from "@/features/entities/components/entity-type-meta";
import type {
  BuiltNetwork,
  EdgeRelationship,
} from "@/features/graph/lib/build-network";
import { resolveColor } from "@/features/graph/lib/canvas-helpers";
import { COMMUNITY_COLORS } from "@/features/graph/lib/graph-analytics";
import {
  guessSelectorType,
  nodeIconIndex,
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

/** Node id of a community bubble on the zoomed-out map. */
export const COMMUNITY_NODE_PREFIX = "community:";
export const communityNodeId = (community: number) =>
  `${COMMUNITY_NODE_PREFIX}${community}`;
/** The community a bubble stands for, or null for an ordinary node. */
export const communityOfNodeId = (id: string): number | null =>
  id.startsWith(COMMUNITY_NODE_PREFIX)
    ? Number(id.slice(COMMUNITY_NODE_PREFIX.length))
    : null;

/**
 * The zoomed-out map: one bubble per community (sized by its members, named after its most
 * central ones) and a line per pair of communities that email each other. Clicking a bubble
 * opens that community.
 */
function buildCommunityNetwork(overview: GraphOverview): BuiltNetwork {
  const graph = new Graph({ multi: false, type: "undirected" });
  const shown = overview.communities.filter((c) => c.coreSize > 0);
  const maxSize = Math.max(1, ...shown.map((c) => c.coreSize));
  shown.forEach((c) => {
    const extra = c.coreSize - c.topMembers.length;
    graph.addNode(communityNodeId(c.community), {
      label: `${c.topMembers.slice(0, 2).join(", ")}${extra > 0 ? ` +${extra.toLocaleString()}` : ""}`,
      entityType: "group",
      type: "entity",
      selectorType: null,
      icon: nodeIconIndex("group", null),
      color: communityColor(c.community),
      x: c.x * POSITION_SCALE,
      y: c.y * POSITION_SCALE,
      size:
        NODE_MIN +
        Math.sqrt(c.coreSize / maxSize) * (NODE_MAX * 1.5 - NODE_MIN),
      sizeByDegree:
        NODE_MIN +
        Math.sqrt(c.coreSize / maxSize) * (NODE_MAX * 1.5 - NODE_MIN),
      sizeByImportance:
        NODE_MIN +
        Math.sqrt(c.coreSize / maxSize) * (NODE_MAX * 1.5 - NODE_MIN),
      community: c.community,
      communityColor: communityColor(c.community),
      isVerified: false,
      isSeed: false,
      isExpanded: false,
    });
  });
  const maxWeight = Math.max(
    1,
    ...overview.communityEdges.map((e) => e.weight)
  );
  overview.communityEdges.forEach((e) => {
    const src = communityNodeId(e.srcCommunity);
    const dst = communityNodeId(e.dstCommunity);
    if (!graph.hasNode(src) || !graph.hasNode(dst) || graph.hasEdge(src, dst))
      return;
    graph.addEdge(src, dst, {
      label: `Emailed · ${Math.round(e.weight).toLocaleString()}`,
      relationships: [],
      relationshipType: "emailed",
      dateStart: null,
      dateEnd: null,
      srcName: graph.getNodeAttribute(src, "label"),
      dstName: graph.getNodeAttribute(dst, "label"),
      weight: e.weight,
      type: "straight",
      size: EDGE_BASE + Math.sqrt(e.weight / maxWeight) * EDGE_EXTRA,
    });
  });
  return {
    graph,
    nodeCount: graph.order,
    edgeCount: graph.size,
    communityCount: shown.length,
  };
}

/**
 * The graph `graph-analytics` stored, with its positions, communities and PageRank -- no layout
 * or metrics run in the browser. Without an open community it is the community map; with one, the
 * community's members plus their neighbours elsewhere (drawn small). Attributes match
 * {@link buildNetwork}'s, so `NetworkCanvas` draws it unchanged.
 */
export function buildOverviewNetwork(overview: GraphOverview): BuiltNetwork {
  if (overview.nodes.length === 0) return buildCommunityNetwork(overview);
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
      icon: nodeIconIndex(node.entityType, selectorType),
      color: GRAPH_NODE_TYPE_META[node.entityType].color,
      x: m.x * POSITION_SCALE,
      y: m.y * POSITION_SCALE,
      size: node.isOutside ? NODE_MIN : byImportance,
      sizeByDegree: node.isOutside ? NODE_MIN : byDegree,
      sizeByImportance: node.isOutside ? NODE_MIN : byImportance,
      isOutside: !!node.isOutside,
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
