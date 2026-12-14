import { PaginatedResponse, SortOrderType } from "@/types/common";

export type PersonSourceType = "manual" | "faceClustering";
export type SexType = "female" | "male";

export type PersonSortFieldType = "relevance" | "name" | "dateCreated" | "dateUpdated";

export interface Person {
  id: string;
  name?: string;
  aliases: string[];
  notes?: string;
  tags: string[];
  dateOfBirth?: string;
  sex?: SexType;
  /** as a document states it */
  placeOfBirth?: string | null;
  /** ISO 3166 alpha-3 codes; a person may hold two */
  nationalities: string[];
  isVerified: boolean;
  source: PersonSourceType;
  dateCreated: string;
  dateUpdated: string;
}

export interface PersonCreate {
  name?: string;
  aliases?: string[];
  notes?: string;
  tags?: string[];
  dateOfBirth?: string;
  sex?: SexType;
  placeOfBirth?: string | null;
  nationalities?: string[];
  isVerified?: boolean;
}

export interface PersonUpdate {
  name?: string;
  aliases?: string[];
  notes?: string;
  tags?: string[];
  dateOfBirth?: string;
  sex?: SexType;
  placeOfBirth?: string | null;
  nationalities?: string[];
  isVerified?: boolean;
}

export interface PersonMergeResult {
  personId: string;
  facesMoved: number;
  matchesMoved: number;
  eventParticipantsMoved: number;
  commentsMoved: number;
  mentionsMoved: number;
  relationshipsMoved: number;
  relationshipCandidatesMoved: number;
  entityMatchesMoved: number;
}

/** Why a person may be the same identity as another. */
export type MergeReason = "sameDateOfBirth" | "facesLookAlike";

export const MERGE_REASON_LABELS: Record<MergeReason, string> = {
  sameDateOfBirth: "same date of birth",
  facesLookAlike: "faces look alike",
};

/** A person who may be the same identity as another -- a merge lead, with what agrees. */
export interface PersonMergeSuggestion extends Person {
  /** Best representative-face similarity; null when the faces weren't what matched. */
  similarityScore: number | null;
  reasons: MergeReason[];
}

export interface PersonSearchParameters {
  query?: string;
  tags?: string[];
  isVerified?: boolean;
  sortBy?: PersonSortFieldType;
  sortOrder?: SortOrderType;
  limit: number;
  page: number;
}

export type PaginatedPersonsResponse = PaginatedResponse<Person>;
