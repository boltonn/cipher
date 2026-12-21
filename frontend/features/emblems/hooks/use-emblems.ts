"use client";

import { emblemsService } from "@/features/emblems/api";
import type {
  EmblemClusterParameters,
  EmblemSearchParameters,
  EmblemSuggestionParameters,
} from "@/features/emblems/types";
import { humanErrorMessage } from "@/lib/api-client";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { toast } from "sonner";

const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const errorText = (error: Error) => (isAxiosError(error) ? humanErrorMessage(error) : error.message);

export function useEmblems(params: EmblemSearchParameters, enabled = true) {
  return useQuery({
    queryKey: ["emblems", "list", params],
    queryFn: () => emblemsService.list(params),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useUnidentifiedEmblems(params: EmblemClusterParameters, enabled = true) {
  return useQuery({
    queryKey: ["emblems", "unidentified", params],
    queryFn: () => emblemsService.listUnidentified(params),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useEmblemSuggestions(params: EmblemSuggestionParameters, enabled = true) {
  return useQuery({
    queryKey: ["emblems", "suggestions", params],
    queryFn: () => emblemsService.listSuggestions(params),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Owners' avatar emblems, `{entityId: emblemId}`, in one request for a whole list. */
export function useEmblemAvatars(entityIds: string[]) {
  const ids = [...new Set(entityIds)].sort();
  return useQuery({
    queryKey: ["emblems", "avatars", ids],
    queryFn: () => emblemsService.getAvatars(ids),
    enabled: ids.length > 0,
    staleTime: 60_000,
  });
}

function useInvalidateEmblems() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["emblems"] });
}

export function useReviewEmblemMatches(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: ({ matchIds, isAccepted }: { matchIds: string[]; isAccepted: boolean }) =>
      emblemsService.reviewMatches(matchIds, isAccepted),
    onSuccess: ({ reviewed }, { isAccepted }) => {
      invalidate();
      toast.success(`${isAccepted ? "Accepted" : "Rejected"} ${plural(reviewed, "suggestion")}`);
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't review the suggestions", { description: errorText(error) }),
  });
}

export function useUnassignEmblems(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: (emblemIds: string[]) => emblemsService.unassign(emblemIds),
    onSuccess: ({ unassigned }) => {
      invalidate();
      toast.success(`Unassigned ${plural(unassigned, "emblem")}`);
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't unassign emblems", { description: errorText(error) }),
  });
}

export function useAssignEmblems(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  const unassign = useUnassignEmblems();
  return useMutation({
    mutationFn: ({ emblemIds, entityId }: { emblemIds: string[]; entityId: string; entityName?: string }) =>
      emblemsService.assign(emblemIds, entityId),
    onSuccess: ({ assigned }, { emblemIds, entityName }) => {
      invalidate();
      toast.success(`Assigned ${plural(assigned, "emblem")} to ${entityName || "the owner"}`, {
        action: { label: "Undo", onClick: () => unassign.mutate(emblemIds) },
      });
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't assign emblems", { description: errorText(error) }),
  });
}

export function useUnrejectEmblems(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: (emblemIds: string[]) => emblemsService.unreject(emblemIds),
    onSuccess: ({ restored }) => {
      invalidate();
      toast.success(`Restored ${plural(restored, "emblem")}`);
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't restore emblems", { description: errorText(error) }),
  });
}

/** Mark emblems "not an emblem"; the toast offers undo. */
export function useRejectEmblems(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  const unreject = useUnrejectEmblems();
  return useMutation({
    mutationFn: (emblemIds: string[]) => emblemsService.reject(emblemIds),
    onSuccess: ({ rejected }, emblemIds) => {
      invalidate();
      toast.success(`Marked ${plural(rejected, "image")} as not an emblem`, {
        action: { label: "Undo", onClick: () => unreject.mutate(emblemIds) },
      });
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't mark as not an emblem", { description: errorText(error) }),
  });
}

/** Make an emblem its owner's avatar. */
export function useSetPrimaryEmblem() {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: (id: string) => emblemsService.setPrimary(id),
    onSuccess: () => {
      invalidate();
      toast.success("Avatar updated");
    },
    onError: (error) => toast.error("Couldn't set the avatar", { description: errorText(error) }),
  });
}
