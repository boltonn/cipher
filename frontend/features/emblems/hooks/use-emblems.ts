"use client";

import { emblemsService } from "@/features/emblems/api";
import type {
  Emblem,
  EmblemBox,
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

/** Take emblems out of their look-alike group: they become a group of their own; the toast offers undo. */
export function useSeparateEmblems(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  const regroup = useMutation({
    mutationFn: (emblems: Emblem[]) =>
      emblemsService.regroup(
        emblems.map((emblem) => emblem.id),
        emblems[0]?.lookAlikeGroup ?? null
      ),
    onSuccess: invalidate,
    onError: (error) => toast.error("Couldn't undo", { description: errorText(error) }),
  });
  return useMutation({
    mutationFn: (emblems: Emblem[]) => emblemsService.separate(emblems.map((emblem) => emblem.id)),
    onSuccess: ({ separated }, emblems) => {
      invalidate();
      toast.success(`Moved ${plural(separated, "image")} into a group of their own`, {
        action: { label: "Undo", onClick: () => regroup.mutate(emblems) },
      });
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't separate the images", { description: errorText(error) }),
  });
}

/** The emblems boxed on one image, rejected ones left out. */
export function useImageEmblems(imageId: string | undefined) {
  return useQuery({
    queryKey: ["emblems", "image", imageId],
    queryFn: () => emblemsService.list({ imageId, page: 1, limit: 100 }),
    enabled: !!imageId,
    select: (page) => page.data.filter((emblem) => !emblem.dateRejected),
  });
}

/** Box an emblem the model missed. */
export function useDrawEmblem(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: ({ imageId, boundingBox }: { imageId: string; boundingBox: EmblemBox }) =>
      emblemsService.draw(imageId, boundingBox),
    onSuccess: () => {
      invalidate();
      toast.success("Emblem added", { description: "The next match-emblems run looks for its owner" });
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't add the emblem", { description: errorText(error) }),
  });
}

/** Redraw an emblem's box. */
export function useSetEmblemBox(onSuccess?: () => void) {
  const invalidate = useInvalidateEmblems();
  return useMutation({
    mutationFn: ({ id, boundingBox }: { id: string; boundingBox: EmblemBox }) => emblemsService.setBox(id, boundingBox),
    onSuccess: () => {
      invalidate();
      toast.success("Box saved");
      onSuccess?.();
    },
    onError: (error) => toast.error("Couldn't save the box", { description: errorText(error) }),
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
