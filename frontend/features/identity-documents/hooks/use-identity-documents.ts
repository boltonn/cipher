import { identityDocumentsService } from "@/features/identity-documents/api";
import type {
  IdentityDocumentCorrection,
  IdentityDocumentListParams,
  MrzCheckRequest,
} from "@/features/identity-documents/types";
import { humanErrorMessage } from "@/lib/api-client";
import { isAxiosError } from "axios";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

export function useIdentityDocuments(
  params: IdentityDocumentListParams,
  { enabled = true }: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: ["identity-documents", "list", params],
    queryFn: () => identityDocumentsService.list(params),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** People whose documents disagree; corrections refresh it (same key prefix). */
export function useDocumentConflicts(params: { datasetIds?: string[]; personId?: string }) {
  return useQuery({
    queryKey: ["identity-documents", "conflicts", params],
    queryFn: () => identityDocumentsService.conflicts(params),
  });
}

export function useIdentityDocument(id: string | null) {
  return useQuery({
    queryKey: ["identity-documents", "detail", id],
    queryFn: () => identityDocumentsService.get(id as string),
    enabled: !!id,
  });
}

/** Live MRZ check while an analyst edits the lines or a checked field; stores nothing. */
export function useMrzCheck(request: MrzCheckRequest) {
  return useQuery({
    queryKey: ["identity-documents", "check-mrz", request],
    queryFn: () => identityDocumentsService.checkMrz(request),
    placeholderData: keepPreviousData,
    enabled: !!request.mrz.trim(),
    staleTime: Infinity,
  });
}

/** Correct, reject or restore; every list and the person pages refresh. */
export function useIdentityDocumentReview(id: string) {
  const qc = useQueryClient();
  const onSuccess = (message: string) => () => {
    qc.invalidateQueries({ queryKey: ["identity-documents"] });
    qc.invalidateQueries({ queryKey: ["entities", "attributes"] });
    toast.success(message);
  };
  const onError = (error: unknown) =>
    toast.error(isAxiosError(error) ? humanErrorMessage(error) : "Couldn't save that change");
  return {
    correct: useMutation({
      mutationFn: (correction: IdentityDocumentCorrection) => identityDocumentsService.correct(id, correction),
      onSuccess: onSuccess("Saved. Run resolve-entities to match the corrected values"),
      onError,
    }),
    reject: useMutation({
      mutationFn: () => identityDocumentsService.reject(id),
      onSuccess: onSuccess("Marked not an identity document"),
      onError,
    }),
    restore: useMutation({
      mutationFn: () => identityDocumentsService.restore(id),
      onSuccess: onSuccess("Restored"),
      onError,
    }),
  };
}
