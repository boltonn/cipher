import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { organizationsService } from "@/features/organizations/api";
import type {
  NameSuggestion,
  NameSuggestionChoice,
  OrganizationPeopleParameters,
} from "@/features/organizations/types";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

/** The hierarchy an organization unit sits in: the units in these datasets and those above them. */
export function useOrganizationTree(entityId: string, datasetIds: string[], enabled = true) {
  return useQuery({
    queryKey: ["entities", entityId, "structure", "tree", datasetIds],
    queryFn: () => organizationsService.getTree(entityId, datasetIds),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** People within / connected to a unit, one row per edge; keeps the last page while the next loads. */
export function useOrganizationPeople(unitId: string | undefined, params: OrganizationPeopleParameters) {
  return useQuery({
    queryKey: ["entities", unitId, "structure", "people", params],
    queryFn: () => organizationsService.listPeople(unitId as string, params),
    enabled: !!unitId,
    placeholderData: keepPreviousData,
  });
}

/** Pending people suggested for a unit or anything below it, from these datasets. */
export function useOrganizationSuggestions(unitId: string, datasetIds: string[]) {
  return useQuery({
    queryKey: ["entities", unitId, "structure", "suggestions", datasetIds],
    queryFn: () => organizationsService.getSuggestions(unitId, datasetIds),
  });
}

/** Accept or reject a suggestion, then refresh every structure view (tree counts, table, suggestions). */
export function useResolveSuggestion() {
  const qc = useQueryClient();
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ candidateId, status }: { candidateId: string; status: "confirmed" | "rejected" }) =>
      organizationsService.resolveSuggestion(candidateId, status),
    onSuccess: () =>
      qc.invalidateQueries({
        predicate: (q) => q.queryKey[0] === "entities" && q.queryKey[2] === "structure",
      }),
    onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn't save that decision"),
  });
}

/** The source passages behind a suggestion, fetched when its dialog opens. */
export function useSuggestionEvidence(candidateId: string | undefined) {
  return useQuery({
    queryKey: ["relationship-candidates", candidateId, "evidence"],
    queryFn: () => organizationsService.getEvidence(candidateId as string),
    enabled: !!candidateId,
  });
}

/** Signature relationships on a unit (or below), from these datasets, whose names are not settled yet. */
export function useNameSuggestions(unitId: string, datasetIds: string[]) {
  return useQuery({
    queryKey: ["entities", unitId, "structure", "name-suggestions", datasetIds],
    queryFn: () => organizationsService.getNameSuggestions(unitId, datasetIds),
  });
}

export function useNameSuggestionEvidence(ids: string[] | undefined) {
  return useQuery({
    queryKey: ["name-suggestions", "evidence", ids],
    queryFn: () => organizationsService.getNameSuggestionEvidence(ids as string[]),
    enabled: !!ids?.length,
  });
}

/** Accept / dismiss a name-level suggestion, then refresh structure views, entity lists and the Resolve queue. */
export function useReviewNameSuggestion() {
  const qc = useQueryClient();
  const refresh = () =>
    qc.invalidateQueries({
      predicate: (q) =>
        q.queryKey[0] === "name-suggestions" ||
        (q.queryKey[0] === "entities" && (q.queryKey[2] === "structure" || q.queryKey[1] === "list")),
    });
  const onError = (error: unknown) =>
    toast.error(error instanceof Error ? error.message : "Couldn't save that decision");
  return {
    accept: useMutation({
      meta: KNOWLEDGE_MUTATION,
      mutationFn: (args: { suggestion: NameSuggestion; source: NameSuggestionChoice; target: NameSuggestionChoice }) =>
        organizationsService.acceptNameSuggestion(args.suggestion, args.source, args.target),
      onSuccess: refresh,
      onError,
    }),
    dismiss: useMutation({
      meta: KNOWLEDGE_MUTATION,
      mutationFn: (suggestion: NameSuggestion) =>
        organizationsService.dismissNameSuggestion(suggestion.mentionRelationshipIds),
      onSuccess: refresh,
      onError,
    }),
  };
}

/** Put organizations under a parent; every knowledge view refreshes. Skipped units are reported, not thrown. */
export function useAddSubUnits() {
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ parentId, unitIds }: { parentId: string; unitIds: string[] }) =>
      organizationsService.addSubUnits(parentId, unitIds),
    onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn't change the hierarchy"),
  });
}

/** Point people's links at another organization in the chart; every knowledge view refreshes. */
export function useMovePeople() {
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ organizationId, relationshipIds }: { organizationId: string; relationshipIds: string[] }) =>
      organizationsService.movePeople(organizationId, relationshipIds),
    onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn't move them"),
  });
}

/** Take an organization out from under its parent. */
export function useRemoveParent() {
  return useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (id: string) => organizationsService.removeParent(id),
    onError: (error) => toast.error(error instanceof Error ? error.message : "Couldn't change the hierarchy"),
  });
}
