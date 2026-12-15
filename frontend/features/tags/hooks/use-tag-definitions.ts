import { humanErrorMessage } from "@/lib/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { toast } from "sonner";
import { tagService } from "../api";
import type { TagDefinitionCreate, TagDefinitionUpdate, TagTargetType } from "../types";

/** The tag vocabulary for a kind of target: what each tag means and whether labelling it queues a step. */
export function useTagDefinitions(targetType: TagTargetType) {
  return useQuery({
    queryKey: ["tags", "definitions", targetType],
    queryFn: () => tagService.definitions(targetType),
    staleTime: 60_000,
  });
}

/** Add a described tag to the vocabulary; tag pickers and filters refresh. */
export function useCreateTagDefinition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: TagDefinitionCreate) => tagService.define(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tags"] }),
    onError: (error) => toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't add that tag"),
  });
}

/** Change a described tag's icon; every tag chip and picker refreshes. */
export function useUpdateTagDefinition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: TagDefinitionUpdate) => tagService.updateDefinition(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tags"] }),
    onError: (error) => toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't change that tag"),
  });
}
