import { apiClient } from "@/lib/api-client";
import type {
  Tag,
  TagDefinition,
  TagDefinitionCreate,
  TagDefinitionUpdate,
  TagSimilar,
  TagSimilarRequest,
  TagStats,
  TagStepStatus,
  TagTarget,
  TagTargetType,
  TagTrainingReadiness,
} from "./types";

export const tagService = {
  /** Every user's and model's decision on a target's tags, newest first. */
  list: async (target: TagTarget): Promise<Tag[]> => {
    const { data } = await apiClient.get<Tag[]>("/tags", {
      params: target,
    });
    return data;
  },
  /** Tag names in use on a kind of target, most used first. */
  names: async (targetType: TagTargetType, limit = 200): Promise<string[]> => {
    const { data } = await apiClient.get<string[]>("/tags/names", {
      params: { targetType, limit },
    });
    return data;
  },
  /** The tag vocabulary for a kind of target, with descriptions, most used first. */
  definitions: async (targetType: TagTargetType): Promise<TagDefinition[]> => {
    const { data } = await apiClient.get<TagDefinition[]>("/tags/definitions", { params: { targetType } });
    return data;
  },
  /** Add a described tag (409 when the name is taken). */
  define: async (payload: TagDefinitionCreate): Promise<TagDefinition> => {
    const { data } = await apiClient.post<TagDefinition>("/tags/definitions", payload);
    return data;
  },
  /** Described tags close in meaning to one being written (name + description), best first. */
  similar: async (payload: TagSimilarRequest): Promise<TagSimilar[]> => {
    const { data } = await apiClient.post<TagSimilar[]>("/tags/definitions/similar", payload);
    return data;
  },
  /** Set a described tag's icon (404 for built-in or undescribed tags). */
  updateDefinition: async (payload: TagDefinitionUpdate): Promise<void> => {
    await apiClient.patch("/tags/definitions", payload);
  },
  /** Where the steps a target's tags start stand on it (e.g. identity document reading). */
  steps: async (target: TagTarget): Promise<TagStepStatus[]> => {
    const { data } = await apiClient.get<TagStepStatus[]>("/tags/steps", { params: target });
    return data;
  },
  /** Per tag and target kind: analyst labels, model coverage, and yours. */
  stats: async (): Promise<TagStats[]> => {
    const { data } = await apiClient.get<TagStats[]>("/tags/stats");
    return data;
  },
  /** Admin only: analyst labels per image tag and which are ready to train. */
  trainingReadiness: async (): Promise<TagTrainingReadiness[]> => {
    const { data } = await apiClient.get<TagTrainingReadiness[]>("/admin/tag-training");
    return data;
  },
  /** Other users whose labels clearing `tag` on these targets would remove. */
  labelAuthors: async (payload: { targetType: TagTargetType; targetIds: string[]; tag: string }): Promise<string[]> => {
    const { data } = await apiClient.post<string[]>("/tags/label-authors", payload);
    return data;
  },
};
