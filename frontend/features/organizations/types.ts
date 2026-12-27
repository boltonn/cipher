import type { EntitySummary, EntityType, RelationshipSource, RelationshipType } from "@/features/entities/types";
import type { PaginatedResponse, SortOrderType } from "@/types/common";

/** One unit of a hierarchy, pointing at its `subOrgOf` parent (cipher.schemas.graph.organization). */
export interface OrganizationTreeNode {
  entity: EntitySummary;
  parentId: string | null;
  /** Pending `subOrgOf` suggestion that would attach this unit; null once confirmed. */
  suggestionId: string | null;
  /** The unit's entity tags (company, division, office...). */
  tags: string[];
  /** People employed by / members of this unit directly. */
  memberCount: number;
  /** People tied to this unit by any other edge. */
  connectedCount: number;
}

/** GET /organizations/{id}/tree -- the whole hierarchy from its top-most ancestor. */
export interface OrganizationTree {
  rootId: string;
  nodes: OrganizationTreeNode[];
}

export type OrganizationAffiliation = "member" | "connected";

export type { RelationshipSource } from "@/features/entities/types";

export type OrganizationPeopleSortKey =
  | "displayName"
  | "role"
  | "unit"
  | "relationshipType"
  | "source"
  | "mentionCount"
  | "fileCount"
  | "dateObservedEnd";

export interface OrganizationPeopleParameters {
  includeSubUnits: boolean;
  /** Only edges found in these datasets. */
  datasetIds?: string[];
  relationshipTypes?: RelationshipType[];
  sources?: RelationshipSource[];
  query?: string;
  role?: string;
  unit?: string;
  isVerified?: boolean;
  page: number;
  limit: number;
  sortBy: OrganizationPeopleSortKey;
  sortOrder: SortOrderType;
}

/** One person<->unit edge (a person appears once per unit/edge they hold). */
export interface OrganizationPerson {
  relationshipId: string;
  person: EntitySummary;
  unit: EntitySummary;
  relationshipType: RelationshipType;
  affiliation: OrganizationAffiliation;
  role: string | null;
  source: RelationshipSource;
  mentionCount: number;
  fileCount: number;
  dateObservedStart: string | null;
  dateObservedEnd: string | null;
}

export type PaginatedOrganizationPeople = PaginatedResponse<OrganizationPerson>;

export type SuggestionMethod =
  | "coMention"
  | "llm"
  | "selectorInference"
  | "manual"
  | "signature"
  | "emailDomain"
  | "namePrefix";

/** Why a unit was proposed under a parent by name (cipher.orchestration.org_structure). */
export interface NamePrefixExplanation {
  /** The words the unit's name starts with. */
  prefix: string;
  /** "name": the parent's whole name; "core": its name without the institution word. */
  via: "name" | "core";
  sharedDomains: string[];
  parent: string;
}

/** The numbers behind an email-domain suggestion (cipher.orchestration.domain_affiliations). */
export interface EmailDomainExplanation {
  domain: string;
  addresses: string[];
  emailsSent: number;
  /** Absent on suggestions made before recipients counted. */
  emailsReceived?: number;
  organization: string;
  organizationSignatures: number;
  domainSignatures: number;
  colleagues: string[];
  otherOrganizations: { name: string; signatures: number }[];
}

/**
 * A pending suggestion on a unit: a person `employedBy` / `memberOf` it,
 * or a sub-organization `subOrgOf` it.
 */
interface OrganizationSuggestionBase {
  candidateId: string;
  entity: EntitySummary;
  unit: EntitySummary;
  relationshipType: RelationshipType;
  role: string | null;
  confidence: number;
}

/** Its `explanation` follows from its `method`. */
export type OrganizationSuggestion = OrganizationSuggestionBase &
  (
    | { method: "emailDomain"; explanation: EmailDomainExplanation | null }
    | { method: "namePrefix"; explanation: NamePrefixExplanation | null }
    | { method: Exclude<SuggestionMethod, "emailDomain" | "namePrefix">; explanation: null }
  );

/** One endpoint mention of a relation, offsets into the source text. */
export interface EvidenceSpan {
  mentionId: string;
  surfaceText: string;
  startOffset: number | null;
  endOffset: number | null;
}

/** GET /entities/relationship-candidates/{id}/evidence -- a source passage behind a suggestion. */
export interface RelationshipEvidence {
  /** null for a whole-email source (e.g. an email-domain suggestion's sent mail). */
  mentionRelationshipId: string | null;
  datasetId: string;
  fileId: string | null;
  extractor: string | null;
  confidence: number;
  attributes: Record<string, string>;
  src: EvidenceSpan | null;
  dst: EvidenceSpan | null;
  snippet: string;
  /** Offset of `snippet` in the source text; span offsets are absolute. */
  snippetOffset: number;
  subject: string | null;
  sender: string | null;
  dateSent: string | null;
}

/** One end of a name-level suggestion: a name as extracted, and what it might be. */
export interface NameSuggestionSide {
  name: string;
  normalizedValue: string;
  entityType: EntityType;
  /** Already resolved to this entity. */
  entity: EntitySummary | null;
  entityIsProvisional: boolean;
  /** The resolver's best guess, from the Resolve queue. */
  guess: EntitySummary | null;
  guessScore: number | null;
  /** Owns the sending address the signature was confirmed against -- preselected. */
  owner: EntitySummary | null;
  ownerAddress: string | null;
  unresolvedMentions: number;
}

/** A signature relationship whose names are not both settled yet (one per name pair). */
export interface NameSuggestion {
  datasetId: string;
  /** What produced it: an email signature, or a membership email (welcome / renewal). */
  extractor: "signature" | "membership";
  relationshipType: RelationshipType;
  source: NameSuggestionSide;
  target: NameSuggestionSide;
  role: string | null;
  sightings: number;
  mentionRelationshipIds: string[];
}

/** The reviewer's answer for one side: an existing entity id, or null to create `displayName`. */
export interface NameSuggestionChoice {
  normalizedValue: string;
  entityType: EntityType;
  entityId: string | null;
  displayName: string;
}

/** POST /organizations/{id}/people/move -- links that couldn't move come back with the reason. */
export interface MovePeopleResult {
  moved: number;
  skipped: { relationshipId: string; reason: string }[];
}

/** POST /organizations/{parentId}/sub-units -- units that couldn't go under the parent come back with the reason. */
export interface SubUnitsResult {
  moved: number;
  skipped: { entityId: string; reason: string }[];
}
