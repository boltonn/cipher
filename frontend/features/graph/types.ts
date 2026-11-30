import type {
  EntityRelationship,
  EntitySummary,
  EntityType,
  RelationshipType,
  SelectorType,
} from "@/features/entities/types";

/** Mirrors `cipher.schemas.graph.analytics` (docs/graph-analytics.md). */
export type GraphProjection = "communication";

export interface NodeMetrics {
  community: number;
  parentCommunity: number;
  isPeripheral: boolean;
  pagerank: number;
  betweenness: number;
  coreness: number;
  degreeIn: number;
  degreeOut: number;
  weightIn: number;
  weightOut: number;
  x: number;
  y: number;
  anomalyScore: number;
  anomalyReasons: string[];
  /** the saved group that put this node in its community */
  fixedGroupId?: string | null;
}

export interface OverviewNode {
  id: string;
  entityType: EntityType;
  displayName: string;
  /** only for selector nodes */
  selectorType?: SelectorType | null;
  isVerified: boolean;
  metrics: NodeMetrics;
}

export interface OverviewEdge {
  srcId: string;
  dstId: string;
  weight: number;
}

export interface CommunitySummary {
  community: number;
  parentCommunity: number;
  size: number;
  coreSize: number;
  topMembers: string[];
  internalWeight: number;
  x: number;
  y: number;
}

export interface GraphOverview {
  datasetId: string;
  projection: GraphProjection;
  dateComputed: string | null;
  /** relationships added or changed since it was computed */
  changesSince: number;
  /** "queued" / "running" while a recompute waits or runs */
  pendingRunStatus: string | null;
  nodes: OverviewNode[];
  edges: OverviewEdge[];
  communities: CommunitySummary[];
  communityEdges: {
    srcCommunity: number;
    dstCommunity: number;
    weight: number;
  }[];
}

export interface GraphOverviewParameters {
  datasetId: string;
  projection?: GraphProjection;
  includePeripheral?: boolean;
  minWeight?: number;
}

export type RelationshipTableSort = "weight" | "recent" | "type";

export interface RelationshipTableSearch {
  datasetId: string;
  /** either end is one of these; empty = the whole dataset */
  entityIds?: string[];
  relationshipTypes?: RelationshipType[];
  query?: string;
  sort?: RelationshipTableSort;
  page?: number;
  limit?: number;
}

export interface RelationshipRow extends EntityRelationship {
  src: EntitySummary;
  dst: EntitySummary;
}

export interface RelationshipRowsPage {
  data: RelationshipRow[];
  total: number;
  page: number;
  limit: number;
}
