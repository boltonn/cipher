"use client";
import { facesService } from "@/features/faces/api";
import type { PaginatedFacesResponse } from "@/features/faces/types";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

/** One row of face cards: the grid is six wide at its widest. */
export const PERSON_FACES_PAGE_SIZE = 6;

/** One page of the faces assigned to a person, best quality first. */
export function usePersonFaces(personId: string | undefined, page: number, limit = PERSON_FACES_PAGE_SIZE) {
  return useQuery<PaginatedFacesResponse, Error>({
    queryKey: ["faces", "by-person", personId, { page, limit }],
    queryFn: () => facesService.search({ personId, sortBy: "qualityScore", sortOrder: "desc", limit, page }),
    placeholderData: keepPreviousData,
    enabled: !!personId,
  });
}
