import type { XywhBox } from "@/components/box-layer";
import { PaginatedResponse, SortOrderType } from "@/types/common";

/** `event`: an event an analyst added to the graph (an entity sharing the event's id); other events aren't nodes. */
export const ENTITY_TYPES = [
  "person",
  "organization",
  "product",
  "location",
  "selector",
  "group",
  "vehicle",
  "event",
] as const;
export type EntityType = (typeof ENTITY_TYPES)[number];

/** A graph node's kind: every node is an entity. Mirrors backend `GraphNodeType = EntityType`. */
export const GRAPH_NODE_TYPES = ENTITY_TYPES;
export type GraphNodeType = EntityType;

export const SELECTOR_TYPES = [
  "phone",
  "email",
  "ip",
  "iban",
  "bankCard",
  "passport",
  "nationalId",
  "imei",
  "imsi",
  "macAddress",
  "socialHandle",
  "cryptoAddress",
  "licensePlate",
  "drivingLicence",
  "domain",
] as const;
export type SelectorType = (typeof SELECTOR_TYPES)[number];

export const SELECTOR_TYPE_LABELS: Record<SelectorType, string> = {
  phone: "Phone",
  email: "Email",
  ip: "IP address",
  iban: "IBAN",
  bankCard: "Bank card",
  passport: "Passport",
  nationalId: "National ID",
  imei: "IMEI",
  imsi: "IMSI",
  macAddress: "MAC address",
  socialHandle: "Social handle",
  cryptoAddress: "Crypto address",
  licensePlate: "License plate",
  drivingLicence: "Driving licence",
  domain: "Website",
};

/** Specific provider / network / scheme within a selector type. Optional. */
export const SELECTOR_SUBTYPES = [
  "telegram",
  "instagram",
  "facebook",
  "whatsapp",
  "signal",
  "twitter",
  "tiktok",
  "vk",
  "odnoklassniki",
  "wechat",
  "qq",
  "weibo",
  "douyin",
  "soroush",
  "bale",
  "rubika",
  "eitaa",
  "skype",
  "linkedin",
  "youtube",
  "snapchat",
  "discord",
  "aim",
  "icq",
  "btcAddress",
  "ethAddress",
  "xmrAddress",
  "tronAddress",
  "ruInn",
  "ruSnils",
  "cnRic",
  "irCodeMelli",
  "usSsn",
] as const;
export type SelectorSubtype = (typeof SELECTOR_SUBTYPES)[number];

/** Which broad SelectorType a subtype rolls up to (mirrors backend SELECTOR_SUBTYPES). */
export const SELECTOR_SUBTYPE_TYPE: Record<SelectorSubtype, SelectorType> = {
  telegram: "socialHandle",
  instagram: "socialHandle",
  facebook: "socialHandle",
  whatsapp: "socialHandle",
  signal: "socialHandle",
  twitter: "socialHandle",
  tiktok: "socialHandle",
  vk: "socialHandle",
  odnoklassniki: "socialHandle",
  wechat: "socialHandle",
  qq: "socialHandle",
  weibo: "socialHandle",
  douyin: "socialHandle",
  soroush: "socialHandle",
  bale: "socialHandle",
  rubika: "socialHandle",
  eitaa: "socialHandle",
  skype: "socialHandle",
  linkedin: "socialHandle",
  youtube: "socialHandle",
  snapchat: "socialHandle",
  discord: "socialHandle",
  aim: "socialHandle",
  icq: "socialHandle",
  btcAddress: "cryptoAddress",
  ethAddress: "cryptoAddress",
  xmrAddress: "cryptoAddress",
  tronAddress: "cryptoAddress",
  ruInn: "nationalId",
  ruSnils: "nationalId",
  cnRic: "nationalId",
  irCodeMelli: "nationalId",
  usSsn: "nationalId",
};

/** How each subtype reads in the UI: a platform's own spelling. */
export const SELECTOR_SUBTYPE_LABELS: Record<SelectorSubtype, string> = {
  telegram: "Telegram",
  instagram: "Instagram",
  facebook: "Facebook",
  whatsapp: "WhatsApp",
  signal: "Signal",
  twitter: "X (Twitter)",
  tiktok: "TikTok",
  vk: "VK",
  odnoklassniki: "Odnoklassniki",
  wechat: "WeChat",
  qq: "QQ",
  weibo: "Weibo",
  douyin: "Douyin",
  soroush: "Soroush",
  bale: "Bale",
  rubika: "Rubika",
  eitaa: "Eitaa",
  skype: "Skype",
  linkedin: "LinkedIn",
  youtube: "YouTube",
  snapchat: "Snapchat",
  discord: "Discord",
  aim: "AIM",
  icq: "ICQ",
  btcAddress: "Bitcoin",
  ethAddress: "Ethereum",
  xmrAddress: "Monero",
  tronAddress: "Tron",
  ruInn: "Russian INN",
  ruSnils: "Russian SNILS",
  cnRic: "Chinese resident ID",
  irCodeMelli: "Iranian Code Melli",
  usSsn: "US SSN",
};

/** The subtypes a selector type can take (social handle -> its platforms). */
export function selectorSubtypesOf(selectorType: SelectorType): SelectorSubtype[] {
  return SELECTOR_SUBTYPES.filter((subtype) => SELECTOR_SUBTYPE_TYPE[subtype] === selectorType);
}

/** `Social handle · Instagram`, or just the type when the subtype is unknown. */
export function selectorLabel(selectorType: SelectorType, subtype?: SelectorSubtype | null): string {
  const type = SELECTOR_TYPE_LABELS[selectorType];
  return subtype ? `${type} · ${SELECTOR_SUBTYPE_LABELS[subtype]}` : type;
}

export const RELATIONSHIP_TYPES = [
  "hasSelector",
  "memberOf",
  "employedBy",
  "subOrgOf",
  "locatedIn",
  "livesAt",
  "emailed",
  "called",
  "messaged",
  "paid",
  "familyOf",
  "appearsInPhotoWith",
  "coMentionOf",
  "owns",
  "participantIn",
] as const;
export type RelationshipType = (typeof RELATIONSHIP_TYPES)[number];

/** A proposed edge awaiting review (`entity_relationship_candidate`), with both ends' names. */
export interface RelationshipSuggestion {
  id: string;
  srcEntityId: string;
  dstEntityId: string;
  srcName?: string | null;
  dstName?: string | null;
  relationshipType: RelationshipType;
  confidence: number;
  /** how it was proposed: `patronymic`, `signature`, `coMention`, … */
  method: string;
  /** e.g. `{ role: "parent" }` on a `familyOf` edge: "src is parent of dst" */
  attributes: { role?: string };
  explanation?: { reason?: string } | null;
}

/** Edges the graph derives at read time (from `event_participant`) -- never in the stored relationship list. */
export const DERIVED_RELATIONSHIPS: RelationshipType[] = ["participantIn"];

/** Edge types dropped from graph views as low-signal (none today; face co-occurrence stays visible). */
export const LOW_SIGNAL_RELATIONSHIPS: RelationshipType[] = [];

/**
 * Inverse of a gender-neutral `familyOf` role, seen from the target's side.
 * Mirrors the backend `FAMILY_ROLE_INVERSE` (cipher.schemas.ontology).
 */
export const FAMILY_ROLE_INVERSE: Record<string, string> = {
  parent: "child",
  child: "parent",
  grandparent: "grandchild",
  grandchild: "grandparent",
  aunt_uncle: "niece_nephew",
  niece_nephew: "aunt_uncle",
  sibling: "sibling",
  spouse: "spouse",
  cousin: "cousin",
  relative: "relative",
};

/** A value an edge may carry in `attributes` (`employedBy` → `role` = job title). */
export interface OntologyEdgeAttribute {
  name: string;
  label: string;
  description: string;
  /** Allowed values; empty = free text */
  values: string[];
}

/** One relationship type from `GET /entities/ontology` -- the single source of truth. */
export interface OntologyRelationship {
  relationshipType: RelationshipType;
  label: string;
  directed: boolean;
  symmetric: boolean;
  allowedSrc: EntityType[];
  allowedDst: EntityType[];
  inverseLabel: string | null;
  description: string;
  attributes: OntologyEdgeAttribute[];
  /** What `weight` counts; null = unweighted */
  weight: string | null;
  /** Not walked by default graph traversal */
  isLowSignal: boolean;
  examples: RelationshipExample[];
}

/** One worked example of an edge, for the ontology reference. */
export interface RelationshipExample {
  src: string;
  srcType: GraphNodeType;
  dst: string;
  dstType: GraphNodeType;
  note: string | null;
}

/** One entity type from `GET /entities/ontology`. */
export interface OntologyEntityType {
  entityType: EntityType;
  label: string;
  labelPlural: string;
  description: string;
  selectorTypes: SelectorType[];
  mentionAttributes: string[];
  /** The pipeline steps that find it in the data; null = none does yet */
  foundBy: string | null;
  examples: string[];
}

export type GroupKind = "emailGroup" | "chatGroup" | "club" | "analystSet";

export type GroupRole = "owner" | "admin" | "member";

/** A field a kind of group needs (or may carry) beyond a name. */
export interface OntologyGroupField {
  name: string;
  description: string;
  isRequired: boolean;
}

/** One kind of group, read from its model in schemas/graph/group.py. */
export interface OntologyGroupKind {
  kind: GroupKind;
  label: string;
  description: string;
  memberEntityTypes: EntityType[];
  memberSelectorTypes: SelectorType[];
  fields: OntologyGroupField[];
  roles: GroupRole[];
}

export interface Ontology {
  entityTypes: EntityType[];
  entities: OntologyEntityType[];
  selectorTypes: SelectorType[];
  selectorSubtypes: Partial<Record<SelectorType, SelectorSubtype[]>>;
  relationships: OntologyRelationship[];
  /** Edges computed at read time (participantIn) -- never stored or added by hand */
  derivedRelationships: OntologyRelationship[];
  groupKinds: OntologyGroupKind[];
  entitySources: OntologySource<EntitySource>[];
  mentionSources: OntologyMentionSource[];
  relationshipSources: OntologySource<RelationshipSource>[];
}

/** What found a mention; `isInBodyText` = its evidence is a span in body text (opens as a text search). */
export interface OntologyMentionSource extends OntologySource<MentionSource> {
  isInBodyText: boolean;
}

/** How an entity or edge came to exist, in the UI's words; `isModelOutput` = shown in the annotation color. */
export interface OntologySource<T extends string> {
  source: T;
  label: string;
  description: string;
  isModelOutput: boolean;
}

export type TraversalDirection = "out" | "in" | "both";
export type MentionedType = "extractedText" | "image" | "structuredField";

/** How a mention was found -- its evidence class. Mirrors backend MentionProvenance. */
export const MENTION_PROVENANCES = ["text", "emailHeader", "metadata", "image", "pattern"] as const;
export type MentionProvenance = (typeof MENTION_PROVENANCES)[number];
export type EntitySource = "extraction" | "manual" | "import" | "faceClustering";

/** What found a mention. Mirrors backend MentionSource (camelCase on the wire). */
export type MentionSource =
  | "nerd"
  | "gliner"
  | "llm"
  | "membership"
  | "alpr"
  | "selectors"
  | "emailHeaders"
  | "signature"
  | "iddoc"
  | "contacts"
  | "tabular"
  | "ics"
  | "manual";

/** How a relationship was established. Mirrors backend RelationshipSource. */
export type RelationshipSource =
  | "manual"
  | "extraction"
  | "selectorInference"
  | "coMention"
  | "faceCooccurrence"
  | "import";
export type EntityMatchStatus = "pending" | "confirmed" | "rejected";

/** POST /entities/groups: an analyst-made group (a saved community, or people picked on the graph). */
export interface GroupCreatePayload {
  datasetId: string;
  name: string;
  /** what kind of group; omitted = an analyst set */
  kind?: GroupKind;
  description?: string;
  memberIds: string[];
  /** stored on each member edge, e.g. savedCommunity */
  evidence?: string;
  /** an email group's address */
  address?: string;
  /** a chat group's app */
  platform?: string;
  chatId?: string;
}

export interface GroupCreated {
  entity: Entity;
  /** members added; entities this kind of group can't take are skipped */
  memberCount: number;
}

export interface Entity {
  id: string;
  /** Every dataset or deck it belongs to: a member of any one can see it. */
  datasetIds: string[];
  entityType: EntityType;
  displayName: string | null;
  displayNameNormalized: string;
  /** Curated alternate names -- not every name resolved to the entity (see ResolvedName). */
  aliases: string[];
  tags: string[];
  notes?: string;
  source: EntitySource;
  isVerified: boolean;
  personId?: string;
  locationId?: string | null;
  /** Minted by the resolver, not yet merged into a canonical entity or promoted. */
  isProvisional: boolean;
  /** only set when entityType === "selector" */
  selectorType?: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  /** selector's country (ISO alpha-2), set only when the value states it (`+44 …`) */
  regionHint?: string | null;
  dateCreated: string;
  dateUpdated: string;
}

/** An entity row in the dataset table: the evidence behind it and its open review work. */
export interface EntityListItem extends Entity {
  mentionCount: number;
  fileCount: number;
  /** named in an email's from / to / cc header */
  isCorrespondent: boolean;
  relationshipCount: number;
  /** Organizations: units directly below this one. */
  subUnitCount: number;
  /** pending Resolve-queue candidates + merge candidates naming this entity */
  pendingMatchCount: number;
  /** entities this auto-created entity may duplicate, best first (Verify list only) */
  mergeSuggestions?: MergeSuggestion[];
}

/** An entity an auto-created entity may be a duplicate of; confirm `matchId` to merge it in. */
export interface MergeSuggestion {
  matchId: string;
  entityId: string;
  entityName: string;
  entityType: EntityType;
  entityIsProvisional: boolean;
  similarityScore: number;
  /** the signals that agree, strongest first */
  features: ResolutionFeature[];
}

export interface EntityBreakdownItem {
  key: string;
  count: number;
}

/** Entity / selector counts for a dataset -- feeds the dataset-view chart. */
export interface EntityBreakdown {
  total: number;
  byEntityType: EntityBreakdownItem[];
  bySelectorType: EntityBreakdownItem[];
  bySelectorSubtype: EntityBreakdownItem[];
}

export interface EntitySummary {
  id: string;
  entityType: EntityType;
  displayName: string | null;
  isVerified: boolean;
  /** Auto-created by resolution: the only kind a merge can fold away. */
  isProvisional: boolean;
}

/** GET /entities/search: a name (`q`) and/or an exact selector value. */
export interface EntitySearchOptions {
  datasetIds: string[];
  q?: string;
  selector?: string;
  limit?: number;
  /** name matches among people, organizations, ... only -- never an email or phone */
  excludeSelectors?: boolean;
}

export interface EntitySearchResult extends EntitySummary {
  matchReason: string;
  score: number;
}

/** What a person's phone is for, as the data labels it (`Home phone:`, `Cell`, `Fax`). */
export type PhoneKind = "home" | "work" | "mobile" | "fax";
export const PHONE_KINDS: PhoneKind[] = ["home", "work", "mobile", "fax"];

export interface RelatedEntity {
  /** the stored edge, for editing it */
  relationshipId?: string | null;
  relationshipType: RelationshipType;
  direction: "out" | "in";
  attributes: Record<string, unknown>;
  entity: EntitySummary;
  /** edge weight -- for emailed, the emails sent that way */
  weight?: number | null;
  /** earliest / latest date the evidence (or an analyst) shows it holding -- for livesAt, when they lived there */
  dateObservedStart?: string | null;
  dateObservedEnd?: string | null;
  /** for selector neighbours: mentions carrying the selector's normalized value */
  mentionCount?: number | null;
  selectorType?: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  normalizedValue?: string | null;
}

export type RelatedEntitySort = "weight" | "recent" | "name";

/** Type-specific detail row (organization / location / selector / person), camelCase. */
export interface EntityDetail {
  /** Location: what kind of place (address, city, airport…). */
  category?: string;
  country?: string;
  address?: string;
  city?: string;
  latitude?: number;
  longitude?: number;
  adminArea?: string;
  selectorType?: SelectorType;
  selectorSubtype?: SelectorSubtype | null;
  rawValue?: string;
  normalizedValue?: string;
  regionHint?: string;
  // person detail (read-only here; name, aliases and notes are on the entity)
  dateOfBirth?: string;
  sex?: string;
  // vehicle detail (the plate is a licensePlate selector it hasSelector)
  make?: string;
  model?: string;
  year?: number;
  color?: string;
  bodyType?: string;
  vin?: string;
  [key: string]: unknown;
}

export interface Mention {
  id: string;
  /** Datasets holding the record it was found in: the text's (a text span) or its file's. */
  datasetIds: string[];
  entityId?: string | null;
  mentionedType: MentionedType;
  /** derived evidence class, sent by the API */
  provenance: MentionProvenance;
  /** The text id of a text span; else the image / contact / file record. */
  mentionedId: string;
  /** The copy, for a copy-level mention (email header, contact); null for a text span. */
  fileId?: string | null;
  surfaceText: string;
  entityType?: EntityType | null;
  selectorType?: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  normalizedValue?: string | null;
  startOffset?: number | null;
  endOffset?: number | null;
  boundingBox?: XywhBox | null;
  fieldPath?: string | null;
  context?: string | null;
  extractor?: string | null;
  extractionModel?: string | null;
  extractionConfidence?: number | null;
  dateCreated: string;
  dateUpdated: string;
}

export interface EntityRelationship {
  id: string;
  datasetIds: string[];
  srcEntityId: string;
  dstEntityId: string;
  relationshipType: RelationshipType;
  directed: boolean;
  weight?: number | null;
  source: string;
  attributes: Record<string, unknown>;
  dateObservedStart?: string | null;
  dateObservedEnd?: string | null;
  dateCreated: string;
  dateUpdated: string;
  /** the analyst who added, edited or accepted it */
  reviewedBy?: string | null;
  dateReviewed?: string | null;
}

/** A traversal node: an entity, or an event. Mirrors backend `GraphNode`. */
export interface GraphNode extends Omit<EntitySummary, "entityType"> {
  entityType: GraphNodeType;
  /** selectors only this actor owns: what "Consolidate selectors" folds into it */
  selectorCount?: number | null;
  /** only for selector nodes */
  selectorType?: SelectorType | null;
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: EntityRelationship[];
  /** the edge limit was hit -- only the heaviest edges came back */
  truncated?: boolean;
}

/** A linked selector plus how many mentions carry its normalized value (any dataset, resolved or not). */
export interface SelectorMention {
  entityId: string;
  selectorType: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  normalizedValue: string | null;
  mentionCount: number;
  /** Distinct files where this address is a From/Sender header (email selectors). */
  sentCount?: number;
  /** Distinct files where this address is a To/Cc/Bcc header (email selectors). */
  receivedCount?: number;
  /** Where the value was found, by source. */
  sources: SelectorSource[];
}

/** Where a selector's value was found by one source; `fileId` (and `focusOffset`) when it is one file. */
export interface SelectorSource {
  source: MentionSource;
  fileCount: number;
  fileId: string | null;
  focusOffset: number | null;
}

/** One phone-parsing region the selector normalizer accepts (ISO-3166-1 alpha-2). */
export interface SelectorRegion {
  code: string;
  callingCode: number;
}

/** One page of the selectors linked to an entity, with each one's usage counts (`PaginatedLinkedSelectorsResponse`). */
export interface PaginatedLinkedSelectorsResponse {
  data: EntitySummary[];
  selectorMentions: SelectorMention[];
  total: number;
  page: number;
  limit: number;
}

export interface EntityProfile {
  entity: Entity;
  detail?: EntityDetail | null;
  selectors: EntitySummary[];
  selectorMentions: SelectorMention[];
  /** mention count keyed by MentionProvenance (text / email_header / metadata / image / pattern) */
  mentionCounts: Partial<Record<MentionProvenance, number>>;
  /** distinct files this entity is mentioned in -- the headline number */
  fileCount: number;
  /** highest-weight neighbours only; full list via GET /entities/{id}/related */
  relatedEntities: RelatedEntity[];
  relatedTotal: number;
  selectorTotal: number;
  topMentions: Mention[];
  faceIds: string[];
}

export type ResolutionBand = "auto" | "review" | "provisional";

export type FeatureLevel = "conflict" | "none" | "weak" | "moderate" | "strong" | "exact";

export interface ResolutionFeature {
  name: string;
  level: FeatureLevel;
  weight: number;
  contribution: number;
  detail?: string | null;
  /** files that show the evidence (first few) */
  fileIds?: string[];
}

export interface ResolutionExplanation {
  score: number;
  band: ResolutionBand;
  autoRule?: string | null;
  blocking: string[];
  candidatesConsidered: number;
  runnerUpScore?: number | null;
  features: ResolutionFeature[];
}

export type DecisionSource = "analyst" | "siblingAuto" | "reconcile" | "systemAuto";

export interface EntityMatch {
  id: string;
  datasetId: string;
  entityId: string;
  mentionId?: string | null;
  /** Name-group key; set (with mentionId null) on group-level rows. */
  normalizedValue?: string | null;
  mentionCount?: number | null;
  provisionalEntityId?: string | null;
  similarityScore: number;
  matchMethod: string;
  decisionSource?: DecisionSource | null;
  explanation?: ResolutionExplanation | null;
  /** Display name + type of `entityId`, populated by the grouped queue only. */
  entityName?: string | null;
  entityType?: EntityType | null;
  /** `personId` of `entityId` when it bridges a person record (grouped queue only). */
  entityPersonId?: string | null;
  /** Display name of `provisionalEntityId` on a merge proposal (merge queue only). */
  provisionalName?: string | null;
  /** `entityId` is a provisional entity, not a canonical one (grouped queue only). */
  entityIsProvisional?: boolean | null;
  /** Pending merge proposals filed against a provisional `entityId` (grouped queue only). */
  entityPendingMergeCount?: number | null;
  status: EntityMatchStatus;
  reviewedBy?: string | null;
  reviewedAt?: string | null;
  reviewNote?: string | null;
  dateCreated: string;
}

/** One card in the grouped resolution review queue. */
export interface EntityMatchGroup {
  datasetId: string;
  normalizedValue: string;
  surface: string;
  mentionCount: number;
  fileCount: number;
  status: EntityMatchStatus;
  top: EntityMatch;
  alternatives: EntityMatch[];
}

export type PaginatedEntityMatchGroupsResponse = PaginatedResponse<EntityMatchGroup> & {
  /** Name groups left out because their only candidates are provisional (auto-created) entities. */
  hiddenProvisionalTotal: number;
};

export interface EntityMatchBatchItem {
  matchId: string;
  status: EntityMatchStatus;
  reviewNote?: string;
}

export interface EntitySearchParameters {
  query?: string;
  datasetIds?: string[];
  entityType?: EntityType;
  selectorType?: SelectorType;
  selectorSubtype?: SelectorSubtype;
  tags?: string[];
  /** Entities with none of these tags. */
  negativeTags?: string[];
  isVerified?: boolean;
  /** Auto-created by the resolver, not yet verified or merged (selectors excluded). */
  provisional?: boolean;
  /** Only entities with a mention in a file carrying none of these source tags. */
  excludeSourceTags?: string[];
  /** Only entities with at least this many mentions. */
  minMentions?: number;
  /** Only entities with a mention found by any of these sources. */
  sources?: MentionSource[];
  country?: string;
  /** true = a country is known (organization / location detail, or a selector that states one), false = none is */
  hasCountry?: boolean;
  /** Organizations: true = no parent unit within `datasetIds`, false = only units of another. */
  isTopLevel?: boolean;
  dateOfBirthFrom?: string;
  dateOfBirthTo?: string;
  limit: number;
  page: number;
  sortBy?: EntitySortKey;
  sortOrder?: SortOrderType;
}

export type EntitySortKey =
  | "displayName"
  | "dateCreated"
  | "dateUpdated"
  | "mentionCount"
  /** most files, then most mentions */
  | "fileCount"
  /** correspondents first, then most files, then most mentions */
  | "evidence"
  | "relevance";

export interface EntityCreatePayload {
  /** Every dataset or deck it belongs to (at least one) */
  datasetIds: string[];
  entityType: EntityType;
  displayName: string;
  tags?: string[];
  notes?: string;
  source?: EntitySource;
  isVerified?: boolean;
}

export interface EntityUpdatePayload {
  displayName?: string;
  aliases?: string[];
  tags?: string[];
  notes?: string;
  isVerified?: boolean;
}

/** A name the evidence uses for an entity (a resolved name group); aliases are the curated subset. */
export interface ResolvedName {
  normalizedValue: string;
  surface: string;
  mentionCount: number;
  isAlias: boolean;
  /** The rule that merged this name group automatically; null when a person decided */
  mergeRule: string | null;
  /** When this spelling came along in an automatic merge: the name the rule matched */
  mergedWith: string | null;
}

/** An entity a selector is linked to by `hasSelector`, and how (`manual`, `selectorInference`, ...). */
export interface SelectorOwner {
  entityId: string;
  displayName: string | null;
  source: string;
}

/** What the data says about who uses a selector (backend `SelectorEvidence`). */
export interface SelectorEvidence {
  entityId: string;
  displayName: string;
  /** Emails with this address in a header. */
  emailCount: number;
  /** Display names seen next to it in headers, most frequent first. */
  names: string[];
  linkedTo: SelectorOwner[];
  /** Shared/automated mailbox (info@, noreply@) that sends under other people's names. */
  isRoleAddress: boolean;
}

export interface SelectorLinkPayload {
  selectorType: SelectorType;
  selectorSubtype?: SelectorSubtype | null;
  rawValue: string;
  regionHint?: string | null;
}

/** A text span's datasets come from its text (`mentionedId`); a copy-level mention's from its file. */
export interface MentionCreatePayload {
  entityId?: string | null;
  mentionedType: MentionedType;
  mentionedId: string;
  fileId?: string | null;
  surfaceText: string;
  entityType?: EntityType | null;
  selectorType?: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  startOffset?: number | null;
  endOffset?: number | null;
  /** Where it is on the photo, for an image mention (a plate). */
  boundingBox?: XywhBox | null;
  context?: string | null;
  extractor?: string;
}

export interface MentionUpdatePayload {
  entityId?: string | null;
  entityType?: EntityType | null;
  selectorType?: SelectorType | null;
  selectorSubtype?: SelectorSubtype | null;
  surfaceText?: string;
  /** Move the span (send both, plus the new `surfaceText`); the backend re-keys its name group. */
  startOffset?: number;
  endOffset?: number;
  /** Moved box of an image mention. */
  boundingBox?: XywhBox;
  context?: string;
}

/** `GET /mentions/{id}/resolution` -- the resolver's scored candidates for a mention's name group. */
export interface MentionResolution {
  mentionId: string;
  normalizedValue?: string | null;
  resolvedEntityId?: string | null;
  resolvedBy?: "system" | "analyst" | null;
  candidates: {
    id: string;
    entityId: string;
    status: EntityMatchStatus;
    similarityScore: number;
    matchMethod: string;
  }[];
}

export interface MentionResolvePayload {
  entityId?: string | null;
  newEntity?: EntityCreatePayload | null;
  newEntityDetail?: Record<string, unknown> | null;
}

/** One distinct unresolved name in the review queue (grouped, not per-mention). */
export interface UnresolvedNameGroup {
  /** resolution runs per dataset, so a name group belongs to one */
  datasetId: string;
  normalizedValue: string;
  surface: string;
  mentionCount: number;
  fileCount: number;
  /** named in an email's from / to / cc header */
  isCorrespondent: boolean;
  sampleContext?: string | null;
  /** the name as written in `sampleContext` */
  sampleSurface?: string | null;
  suggestedType?: EntityType | null;
  /** Pending resolutions: entities the resolver proposes this name group is, best first. */
  resolutions: EntityMatch[];
  /** Entities only in other datasets you can see with this exact full name: possibly the same, never linked automatically. */
  elsewhere?: NameElsewhere[];
}

/** An entity in another dataset with the same full name as an unresolved name (backend `NameElsewhere`). */
export interface NameElsewhere {
  entityId: string;
  displayName: string;
  entityType: EntityType;
  isVerified: boolean;
  /** Its datasets you can see. */
  datasetNames: string[];
}

export interface ResolveNameGroupPayload {
  datasetId: string;
  normalizedValue: string;
  entityType: EntityType;
  /** attach to an existing entity; omit to create a new one from the name */
  entityId?: string;
  displayName?: string;
  /** only the name's mentions in these files (decide per file); all files when omitted */
  fileIds?: string[];
}

/** A resolved person named in the same file whose given name or surname is this one-word name. */
export interface NamedPerson {
  entityId: string;
  displayName: string;
}

/** A person named in full in some of a one-word name's files -- the only such person in each of them. */
export interface NamedPersonFiles extends NamedPerson {
  fileIds: string[];
}

/** One file where an unresolved name appears -- the unit of a per-file decision. */
export interface NameGroupFile {
  fileId: string;
  filename?: string | null;
  mentionCount: number;
  context?: string | null;
  /** the name as written in `context` */
  surface?: string | null;
  /** where that first mention starts in the file's text (the file page's `?focus=`) */
  startOffset?: number | null;
  /** full names in this file the one-word name could stand for */
  namedPeople: NamedPerson[];
}

export interface NameGroupKey {
  datasetId: string;
  normalizedValue: string;
  /** display name if a new entity is created for this group */
  displayName?: string;
}

export interface ResolveNameGroupsPayload {
  groups: NameGroupKey[];
  entityType: EntityType;
  /** attach every group to this entity; omit to create a new entity per group */
  entityId?: string;
}

export type PaginatedEntitiesResponse = PaginatedResponse<EntityListItem>;
export type PaginatedMentionsResponse = PaginatedResponse<Mention>;

/** One file holding evidence for an entity, whatever found it. Mirrors `EntitySourceFile`. */
export interface EntitySourceFile {
  fileId: string;
  datasetId: string;
  filename: string;
  filetypeGroup: string;
  /** email subject or document title */
  title?: string | null;
  dateContent?: string | null;
  /** what found the evidence */
  sources: MentionSource[];
  mentionCount: number;
  /** first text offset of the evidence, when any is a span in the file's text */
  focusOffset?: number | null;
}
export type PaginatedEntitySourceFilesResponse = PaginatedResponse<EntitySourceFile>;
export type PaginatedUnresolvedNamesResponse = PaginatedResponse<UnresolvedNameGroup>;
export type PaginatedNameGroupFilesResponse = PaginatedResponse<NameGroupFile>;
export type PaginatedRelationshipsResponse = PaginatedResponse<EntityRelationship>;
export type PaginatedRelatedEntitiesResponse = PaginatedResponse<RelatedEntity>;
export type PaginatedEntityMatchesResponse = PaginatedResponse<EntityMatch>;

/** A person tied to an organization by `employedBy` / `memberOf`. */
export interface OrganizationMember {
  entity: EntitySummary;
  relationshipType: RelationshipType;
  role?: string | null;
}

/** GET /organizations/{id}/structure -- an organization's hierarchy, locations and people (from edges). */
export interface OrganizationStructure {
  /** Parent first, then its parent, … */
  ancestors: EntitySummary[];
  children: EntitySummary[];
  locations: EntitySummary[];
  members: OrganizationMember[];
}

/** One value the data gives an entity attribute, and the evidence for it (`AttributeValue`). */
export interface AttributeValue {
  value: string;
  mentionCount: number;
  fileCount: number;
  /** Up to 5 files holding it. */
  files: { id: string; path: string }[];
  sources: MentionSource[];
}

/** Every value the data gives one attribute of an entity, most evidence first (`EntityAttributeValues`). */
export interface EntityAttributeValues {
  attribute: string;
  values: AttributeValue[];
  /** The entity's stored value(s): a person's date of birth, sex, place of birth or nationalities. */
  chosen: string[];
  /** A real entity has only one. */
  isOneValue: boolean;
  /** A one-value attribute with more than one value in the data and none stored (a stored value settles it). */
  isConflicting: boolean;
}

/** Evidence about an entity that can sit in content the reader can't see (backend `RestrictedEvidenceKind`). */
export type RestrictedEvidenceKind = "mention" | "face" | "identityDocument" | "event" | "relationship";

/** How much evidence of one kind the reader can't see, and the discoverable datasets that would grant it. */
export interface RestrictedEvidence {
  kind: RestrictedEvidenceKind;
  count: number;
  datasets: { id: string; name: string }[];
  /** Datasets holding it that aren't discoverable (named only as "a dataset you can't see"). */
  hiddenDatasetCount: number;
}
