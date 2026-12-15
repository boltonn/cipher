/** What a tag is on: file bytes by sha256 (images + every copy of a file), any entity, or an event. */
export type TagTargetType = "content" | "entity" | "event";

export interface TagTarget {
  targetType: TagTargetType;
  /** sha256 for content (an image's id); the entity / event id otherwise. */
  targetId: string;
}

/** Whether an image tag has enough analyst labels to train its classifier head (admin). */
export interface TagTrainingReadiness {
  tag: string;
  /** Images an analyst labelled with the tag. */
  positives: number;
  /** Images an analyst said are not the tag. */
  negatives: number;
  /** Positives a head needs before training includes the tag. */
  minPositives: number;
  isReady: boolean;
}

/** How one tag is used on one kind of target (`TagStats`). */
export interface TagStats {
  tag: string;
  targetType: TagTargetType;
  /** Targets an analyst labelled with the tag. */
  labelled: number;
  /** Targets an analyst said are not the tag. */
  rejected: number;
  /** Targets a model tagged or scored. */
  predicted: number;
  /** Of the analyst labels, how many are yours. */
  byYou: number;
  dateLastUsed: string;
}

export interface Tag extends TagTarget {
  id: string;
  tag: string;
  label: "positive" | "negative" | null;
  score: number | null;
  sourceType: "user" | "model";
  /** User id for a user, model name/version for a model. */
  sourceName: string;
  sourceDisplayName: string;
  dateUpdated: string;
}

/** How a tag filter matches: labelled this, labelled not this, or a model prediction nobody labelled yet. */
/** Whether a filtered tag must apply (`positive`) or must not (`negative`). */
export type TagFilterState = "positive" | "negative";

/** Tag filters split by state -- the same fields the backend search params take. */
export interface TagFilterValue {
  tags?: string[];
  negativeTags?: string[];
  /** true: an analyst labelled it; false: only a model scored it; omitted: either. */
  isVerified?: boolean;
}

/** A tag in the vocabulary of one kind of target (`TagDefinition`). */
export interface TagDefinition {
  name: string;
  targetType: TagTargetType;
  /** What the tag means; null for a name in use that nobody described. */
  description: string | null;
  /** Icon name (lucide, kebab-case) shown with the tag; null for none. */
  icon: string | null;
  /** The step an analyst's label queues for the content (e.g. `identityDocument`). */
  step: string | null;
  /** Defined in code: models write it or a step reads it. */
  isBuiltIn: boolean;
  /** Targets tagged or scored with it. */
  count: number;
}

export interface TagDefinitionCreate {
  name: string;
  targetType: TagTargetType;
  description: string;
  icon?: string | null;
}

/** Change how a described tag is shown (`TagDefinitionUpdate`). */
export interface TagDefinitionUpdate {
  name: string;
  targetType: TagTargetType;
  icon: string | null;
}

/** Where a tag's step stands on one piece of content (`TagStepStatus`). */
export interface TagStepStatus {
  tag: string;
  step: string;
  /** Copies of the content waiting for the step. */
  pending: number;
  /** Copies where the step already found something (nothing to queue). */
  found: number;
}

export interface TagSimilarRequest {
  targetType: TagTargetType;
  name: string;
  description: string;
}

/** An existing described tag close in meaning to one being written. */
export interface TagSimilar {
  name: string;
  description: string;
  icon: string | null;
  /** Cosine similarity of name + description, 0-1. */
  score: number;
}
