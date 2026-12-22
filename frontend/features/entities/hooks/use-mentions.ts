"use client";

import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { mentionsService } from "@/features/entities/api";
import type {
  MentionCreatePayload,
  MentionResolvePayload,
  MentionUpdatePayload,
  NameGroupKey,
  ResolveNameGroupPayload,
  ResolveNameGroupsPayload,
  MentionSource,
} from "@/features/entities/types";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

/** All mentions anchored in one file's extracted text (feeds the highlight overlay). */
export function useFileMentions(fileId: string | undefined) {
  return useQuery({
    queryKey: ["mentions", "file", fileId],
    queryFn: () => mentionsService.list({ fileId: fileId as string, limit: 500 }),
    enabled: !!fileId,
    staleTime: 15_000,
  });
}

/** An email file's From / To / Cc / Bcc mentions: each header slot's name and address, and what they resolve to. */
export function useEmailHeaderMentions(fileId: string | undefined) {
  return useQuery({
    queryKey: ["mentions", "file", fileId, "emailHeader"],
    queryFn: () => mentionsService.list({ fileId: fileId as string, provenance: "emailHeader", limit: 500 }),
    enabled: !!fileId,
    staleTime: 15_000,
  });
}

/** The resolver's scored candidates for one mention's name group. */
export function useMentionResolution(mentionId: string | undefined) {
  return useQuery({
    queryKey: ["mentions", "resolution", mentionId],
    queryFn: () => mentionsService.getResolution(mentionId as string),
    enabled: !!mentionId,
  });
}

/** Entities other mentions of this value already resolve to, most mentions first -- "elsewhere this is …". */
export function useValueResolvedEntities(datasetId: string, normalizedValue: string | undefined) {
  return useQuery({
    queryKey: ["mentions", "value-entities", datasetId, normalizedValue],
    queryFn: () =>
      mentionsService.list({
        datasetId,
        normalizedValue: normalizedValue as string,
        resolved: true,
        limit: 200,
      }),
    enabled: !!normalizedValue,
    select: (page) => {
      const counts = new Map<string, number>();
      for (const m of page.data) if (m.entityId) counts.set(m.entityId, (counts.get(m.entityId) ?? 0) + 1);
      return [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([entityId, count]) => ({ entityId, count }));
    },
  });
}

/** The Resolve queue: one row per unresolved name group, with its suggested resolutions. */
export function useUnresolvedNameGroups(params: {
  datasetIds: string[];
  q?: string;
  hasResolution?: boolean;
  entityId?: string;
  excludeSourceTags?: string[];
  ambiguous?: boolean;
  minMentions?: number;
  sources?: MentionSource[];
  sortBy?: "evidence" | "fileCount" | "mentionCount" | "displayName";
  page: number;
}) {
  return useQuery({
    queryKey: ["mentions", "unresolved-names", params],
    queryFn: () =>
      mentionsService.listUnresolvedNames({
        ...params,
        q: params.q || undefined,
      }),
    enabled: params.datasetIds.length > 0,
    placeholderData: keepPreviousData,
  });
}

export function useResolveNameGroup(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (payload: ResolveNameGroupPayload) => mentionsService.resolveNameGroup(payload),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

/** Files of one unresolved name, for deciding per file. */
export function useNameGroupFiles(
  params: { datasetId: string; normalizedValue: string; unclaimed?: boolean; namedEntityId?: string; page: number },
  enabled: boolean
) {
  return useQuery({
    queryKey: ["mentions", "name-group-files", params],
    queryFn: () => mentionsService.listNameGroupFiles(params),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useNameGroupNamedPeople(params: { datasetId: string; normalizedValue: string }, enabled: boolean) {
  return useQuery({
    queryKey: ["mentions", "name-group-named-people", params],
    queryFn: () => mentionsService.listNameGroupNamedPeople(params),
    enabled,
  });
}

export function useDismissNameGroup(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (vars: { datasetId: string; normalizedValue: string; fileIds?: string[] }) =>
      mentionsService.dismissNameGroup(vars),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

export function useRenameNameGroup() {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (vars: { datasetId: string; normalizedValue: string; name: string }) =>
      mentionsService.renameNameGroup(vars),
    onSuccess: invalidate,
  });
}

export function useSetNameGroupAmbiguous(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (vars: { datasetId: string; normalizedValue: string; isAmbiguous: boolean }) =>
      mentionsService.setNameGroupAmbiguous(vars),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

export function useResolveNameGroups() {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (payload: ResolveNameGroupsPayload) => mentionsService.resolveNameGroups(payload),
    onSuccess: invalidate,
  });
}

export function useDismissNameGroups() {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (groups: NameGroupKey[]) => mentionsService.dismissNameGroups(groups),
    onSuccess: invalidate,
  });
}

function useMentionInvalidation() {
  const qc = useQueryClient();
  return () => {
    // Resolution lookups only go stale: the open popover's mention may have just been deleted or replaced.
    qc.invalidateQueries({
      queryKey: ["mentions"],
      predicate: (q) => q.queryKey[1] !== "resolution",
    });
    qc.invalidateQueries({
      queryKey: ["mentions", "resolution"],
      refetchType: "none",
    });
    qc.invalidateQueries({ queryKey: ["entities"] });
    // Search results only go stale: refetching now would reshuffle the list and move the open preview mid-labelling.
    qc.invalidateQueries({ queryKey: ["search"], refetchType: "none" });
  };
}

export function useCreateMention(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (payload: MentionCreatePayload) => mentionsService.create(payload),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

export function useUpdateMention(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ id, payload }: { id: string; payload: MentionUpdatePayload }) => mentionsService.update(id, payload),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

export function useResolveMention(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ id, payload }: { id: string; payload: MentionResolvePayload }) =>
      mentionsService.resolve(id, payload),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}

export function useDeleteMention(onSuccess?: () => void) {
  const invalidate = useMentionInvalidation();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (id: string) => mentionsService.delete(id),
    onSuccess: () => {
      invalidate();
      onSuccess?.();
    },
  });
}
