import type { PaginatedResponse } from "@/types/common";

export type EmblemStatus = "assigned" | "unassigned" | "rejected";
export type EmblemAssignmentMethod = "manual" | "automatic";
export type EmblemMatchMethod = "name" | "appearance";
export type EmblemMatchStatus = "pending" | "confirmed" | "rejected";

/** A logo, crest, seal, patch or flag in an image (the whole logo file, or a box on a page or photo). */
export interface Emblem {
  id: string;
  /** sha256 of the image the emblem is in */
  imageId: string;
  boundingBox: Record<string, number>;
  detectorModel: string | null;
  detectionConfidence: number | null;
  /** dHash of the emblem, 64 bits as hex */
  perceptualHash: string | null;
  /** Set when an analyst separated it from a look-alike group. */
  lookAlikeGroup: string | null;
  /** The words written in the mark, as printed (read by a vision model) */
  wordmark: string | null;
  /** The organization the model says the mark identifies: a machine suggestion */
  suggestedOwner: string | null;
  datasetIds: string[];
  /** The organization or club it identifies */
  entityId: string | null;
  entityName: string | null;
  assignmentMethod: EmblemAssignmentMethod | null;
  assignmentConfidence: number | null;
  isRepresentative: boolean;
  /** The owner's avatar */
  isPrimary: boolean;
  dateRejected: string | null;
  rejectionMethod: EmblemAssignmentMethod | null;
  /** A file with this image */
  fileId: string | null;
  /** Distinct documents and emails holding this image */
  documentCount: number;
  pendingMatchCount: number;
  dateCreated: string;
  /** Last change, e.g. its box redrawn */
  dateUpdated: string | null;
}

/** A box normalized to the upright image (cipher.schemas.identity.emblem.EmblemBox). */
export interface EmblemBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface EmblemSearchParameters {
  datasets?: string[];
  status?: EmblemStatus;
  entityId?: string;
  /** Only emblems in this image (sha256) */
  imageId?: string;
  page: number;
  limit: number;
}

export type PaginatedEmblems = PaginatedResponse<Emblem>;

/** Unassigned emblems that look alike: one unidentified mark. */
export interface EmblemCluster {
  /** Most-seen first */
  emblems: Emblem[];
  /** Distinct documents and emails holding any of them */
  documentCount: number;
}

export interface EmblemClustersResponse {
  data: EmblemCluster[];
  total: number;
}

export interface EmblemClusterParameters {
  datasets?: string[];
  page: number;
  limit: number;
}

export interface EmblemSuggestionParameters extends EmblemClusterParameters {
  /** Only proposals for this owner */
  entityId?: string;
}

/** One proposed owner for a group of look-alike emblems, accepted or rejected together. */
export interface EmblemSuggestion {
  entityId: string;
  entityName: string | null;
  /** organization, or group for a club */
  entityType: string;
  /** The strongest reason among the group's proposals */
  matchMethod: EmblemMatchMethod;
  similarityScore: number;
  /** Every proposal in the group */
  matchIds: string[];
  /** Most-seen first */
  emblems: Emblem[];
  documentCount: number;
  /** The owner's avatar or another of its emblems, to compare with */
  ownerEmblemId: string | null;
}

export type PaginatedEmblemSuggestions = PaginatedResponse<EmblemSuggestion>;

/** `{owner entity id: emblem id}` of each owner's primary emblem. */
export type EmblemAvatars = Record<string, string>;
