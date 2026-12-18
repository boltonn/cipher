import type {
  EntityRelationship,
  EntitySummary,
  EntityType,
  RelationshipType,
  SelectorType,
} from "@/features/entities/types";

/** Mirrors `cipher.schemas.graph.analytics` (docs/entities.md §4). */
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
  displayName: string | null;
  /** only for selector nodes */
  selectorType?: SelectorType | null;
  isVerified: boolean;
  /** a neighbour in another community, sent so the open community's links out can be named */
  isOutside?: boolean;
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
  /** members of the opened community; a large one draws only its most important */
  memberCount: number;
  communities: CommunitySummary[];
  /** the dataset's strongest outliers, any community */
  outliers: OverviewNode[];
  communityEdges: {
    srcCommunity: number;
    dstCommunity: number;
    weight: number;
  }[];
}

export interface GraphOverviewParameters {
  datasetId: string;
  /** load this community's members and edges; without it only the communities come back */
  community?: number;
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

/** What one piece of a relationship's evidence is. Mirrors backend `RelationshipEvidenceKind`. */
export type RelationshipEvidenceKind =
  | "extracted"
  | "email"
  | "sameField"
  | "table"
  | "photo"
  | "suggestion"
  | "analyst";

/** One relationship as drawn; an owner stands for the addresses it owns. */
export interface RelationshipEvidenceParameters {
  srcEntityId: string;
  dstEntityId: string;
  relationshipType: RelationshipType;
  page?: number;
  limit?: number;
}

/** One file, photo or decision behind a relationship. Mirrors backend `RelationshipEvidence`. */
export interface RelationshipEvidence {
  kind: RelationshipEvidenceKind;
  fileId: string | null;
  /** email subject or file name */
  title: string | null;
  dateObserved: string | null;
  /** the sentence an extractor read the relationship from */
  snippet: string | null;
  /** who or what found it: extractor, method, header field */
  detail: string | null;
  focusOffset: number | null;
  reviewerName: string | null;
}

export interface RelationshipEvidencePage {
  data: RelationshipEvidence[];
  total: number;
  page: number;
  limit: number;
  hasMore: boolean;
}
