import { PaginatedResponse, SortOrderType } from "@/types/common";
import type { FoundIn } from "@/features/search/types";

export type ImageSortFieldType = "similarity" | "dateTaken" | "tagScore";

/** `positive` -> `tags`, `negative` -> `negativeTags`; omitted clears the label. */
export type ModelTagType = "positive" | "negative";

export interface ImageTagRequest {
  imageIds: string[];
  tag: string;
  type?: ModelTagType;
}

/** One tag's labels for many images, saved in one call. */
export interface ImageAnnotateRequest {
  tag: string;
  positive: string[];
  negative: string[];
  /** Images to unlabel. */
  cleared: string[];
}

export interface ImageTagResult {
  updated: number;
}

export interface BaseImageSearchParameters {
  dateFrom?: string;
  dateTo?: string;
  datasets?: string[];
  filetypes?: string[];
  /** Held by a file found any of these ways; omitted: anywhere. */
  foundIn?: FoundIn[];
  /** Is any of these (by `isVerified`). Images tagged `blank` are left out unless it is one of them. */
  tags?: string[];
  /** Is not any of these (by `isVerified`). */
  negativeTags?: string[];
  /** true: an analyst labelled it; false: unlabelled, a model scored it against `minTagScore`; omitted: either. */
  isVerified?: boolean;
  minTagScore?: number;
  sortBy?: ImageSortFieldType;
  sortOrder?: SortOrderType;
  limit: number;
  page: number;
}
export interface ImageSimilaritySearchParameters extends BaseImageSearchParameters {
  minSimilarity?: number;
}

export interface TextImageKnnSearchRequest extends ImageSimilaritySearchParameters {
  query: string;
}

export interface ImagePublic {
  id: string;
  /** Set only on single-occurrence responses (e.g. GET /files/{id}/image); absent on search rows. */
  fileId?: string;
  width: number;
  height: number;
  cameraMake?: string;
  cameraModel?: string;
  focalLength?: number;
  aperture?: number;
  iso?: number;
  dateTaken?: string;
  gpsAltitude?: number;
  /** Positive labels: the image is this. */
  tags: string[];
  /** Negative labels: the image is explicitly not this. */
  negativeTags: string[];
  /** Model confidence (0-1) per tag -- a prediction, not a label. */
  tagScores: Record<string, number>;
  embeddingModel?: string | null;
}

export type PaginatedImagesResponse = PaginatedResponse<ImagePublic>;

export interface ImageSimilarityResult extends ImagePublic {
  similarityScore: number;
}

export type PaginatedImageSimilarityResponse = PaginatedResponse<ImageSimilarityResult>;
