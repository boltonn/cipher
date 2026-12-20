"use client";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { useDiscoverableMatches } from "@/features/datasets/hooks/use-discoverable-matches";
import { imagesService } from "@/features/images/api";
import type {
  ImageSimilaritySearchParameters,
  PaginatedImagesResponse,
  PaginatedImageSimilarityResponse,
} from "@/features/images/types";
import { PaginationModeType } from "@/types/common";
import { usePageNumber } from "@/hooks/use-fit-page";
import { useInfiniteQuery, useQuery, type InfiniteData } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { handoffDates, readHandoff } from "@/features/global-search/handoff";

export type ImageFilters = Omit<ImageSimilaritySearchParameters, "page">;

type ImageQueryResponse = PaginatedImagesResponse | PaginatedImageSimilarityResponse;

type ImageSearchKey = [
  string,
  string,
  {
    file: string | undefined;
    id: string | null;
    text: string | null;
  } & ImageFilters,
];

type ImageSearchKeyPaginated = [
  string,
  string,
  "paginated",
  number,
  {
    file: string | undefined;
    id: string | null;
    text: string | null;
  } & ImageFilters,
];

/** Unverified predictions are reviewed most-confident first; everything else keeps the default sort. */
const withSort = (filters: ImageFilters): ImageFilters =>
  filters.isVerified === false && filters.tags?.length ? { ...filters, sortBy: "tagScore" } : filters;

export const useSearchController = (
  mode: PaginationModeType = "infinite",
  {
    initialImageId = null,
    pageSize,
  }: {
    initialImageId?: string | null;
    /** Paged mode: how many fit on screen (undefined until measured, which holds the query). */
    pageSize?: number;
  } = {}
) => {
  // "See all" from global search: its text query, datasets and dates.
  // A deep link (?id=) wins over a handoff.
  const [handoff] = useState(() => (initialImageId ? null : readHandoff("images")));
  const [file, setFile] = useState<File | null>(() => handoff?.photo ?? null);
  const [id, setId] = useState<string | null>(() => initialImageId);
  const [text, setText] = useState<string | null>(() => handoff?.query || null);
  const [page, setPage] = usePageNumber(pageSize);

  const scope = useDatasetScope(handoff?.datasetIds, { startWithAll: !!initialImageId });
  const datasetIds = scope.datasetIds;
  const [ownFilters, setFilters] = useState<ImageFilters>(() => ({
    sortOrder: "desc",
    minSimilarity: 0,
    limit: 20,
    ...handoffDates(handoff?.filters),
  }));
  const filters = useMemo<ImageFilters>(
    () => ({ ...ownFilters, datasets: datasetIds.length ? datasetIds : undefined }),
    [ownFilters, datasetIds]
  );
  // Different photos can share a filename, so results are cached by the file itself.
  const fileKey = file ? `${file.name}:${file.size}:${file.lastModified}` : undefined;

  // Infinite query for infinite scroll mode
  const {
    data: infiniteData,
    isPending: infiniteIsPending,
    isLoading: infiniteIsLoading,
    isFetching: infiniteIsFetching,
    fetchNextPage,
    fetchPreviousPage,
    hasNextPage,
    hasPreviousPage,
    isFetchingNextPage,
    isFetchingPreviousPage,
    error: infiniteError,
  } = useInfiniteQuery<ImageQueryResponse, Error, InfiniteData<ImageQueryResponse>, ImageSearchKey, number>({
    queryKey: ["images", "search", { file: fileKey, id, text, ...filters }],
    queryFn: ({ pageParam = 1 }) => {
      const currentParams: ImageSimilaritySearchParameters = {
        ...withSort(filters),
        page: pageParam,
      };

      if (file) return imagesService.searchByUpload(file, currentParams);
      if (id) return imagesService.searchById(id, currentParams);
      if (text) return imagesService.searchByText({ query: text, ...currentParams });
      return imagesService.searchGeneral(currentParams);
    },
    initialPageParam: 1,
    getNextPageParam: (lastPage: ImageQueryResponse) => {
      if (lastPage.hasMore) {
        return lastPage.page + 1;
      }
      return undefined;
    },
    getPreviousPageParam: (firstPage: ImageQueryResponse) => {
      return firstPage.page > 1 ? firstPage.page - 1 : undefined;
    },
    enabled: mode === "infinite" && !scope.isPending,
  });

  // Regular query for paginated mode
  const {
    data: paginatedData,
    isPending: paginatedIsPending,
    isLoading: paginatedIsLoading,
    isFetching: paginatedIsFetching,
    error: paginatedError,
  } = useQuery<ImageQueryResponse, Error>({
    queryKey: [
      "images",
      "search",
      "paginated",
      page,
      { file: fileKey, id, text, ...filters, limit: pageSize },
    ] as ImageSearchKeyPaginated,
    queryFn: () => {
      const currentParams: ImageSimilaritySearchParameters = {
        ...withSort(filters),
        limit: pageSize ?? filters.limit,
        page,
      };

      if (file) return imagesService.searchByUpload(file, currentParams);
      if (id) return imagesService.searchById(id, currentParams);
      if (text) return imagesService.searchByText({ query: text, ...currentParams });
      return imagesService.searchGeneral(currentParams);
    },
    enabled: mode === "normal" && pageSize !== undefined && !scope.isPending,
  });

  const isSimilarityMode = !!(file || id || text);

  const queryLabel = text ?? (file ? file.name : id ? "Similar to image" : undefined);

  const currentPage = useMemo(() => {
    if (mode === "infinite") {
      if (!infiniteData) return 1;
      return infiniteData.pageParams[infiniteData.pageParams.length - 1] as number;
    }
    return page;
  }, [mode, infiniteData, page]);

  const actions = {
    handleUpload: (newFile: File) => {
      setFile(newFile);
      setId(null);
      setText(null);
      setPage(1);
    },
    handleText: (query: string) => {
      setText(query);
      setFile(null);
      setId(null);
      setPage(1);
    },
    handleSimilar: (imageId: string) => {
      setId(imageId);
      setFile(null);
      setText(null);
      setPage(1);
    },
    clearSearch: () => {
      setFile(null);
      setId(null);
      setText(null);
      setPage(1);
    },
    handlePageChange: (newPage: number) => {
      setPage(newPage);
    },
  };

  // Discoverable datasets the reader can't open holding the query photo or a near-identical one.
  // Search by text isn't checked: its scores can't tell a real match from none.
  const discoverable = useDiscoverableMatches({
    queryKey: ["images", { file: fileKey, id, ...filters }],
    queryFn: () => {
      const params = { ...filters, page: 1 };
      return file
        ? imagesService.searchDiscoverableByUpload(file, params)
        : imagesService.searchDiscoverable(id ?? "", params);
    },
    canCheck: !!(file || id) && (mode === "infinite" ? !!infiniteData : !!paginatedData),
  });

  // Return unified interface
  return {
    discoverable,
    // Data
    data: mode === "infinite" ? infiniteData : undefined,
    paginatedData: mode === "normal" ? paginatedData : undefined,

    // Loading states
    isPending: mode === "infinite" ? infiniteIsPending : paginatedIsPending,
    isLoading: mode === "infinite" ? infiniteIsLoading : paginatedIsLoading,
    isFetching: mode === "infinite" ? infiniteIsFetching : paginatedIsFetching,

    // Infinite query specific
    fetchNextPage,
    fetchPreviousPage,
    hasNextPage,
    hasPreviousPage,
    isFetchingNextPage,
    isFetchingPreviousPage,

    // Error
    error: mode === "infinite" ? infiniteError : paginatedError,

    // Common
    actions,
    currentPage,
    filters,
    setFilters,
    setDatasetIds: (ids: string[]) => {
      scope.setDatasetIds(ids);
      setPage(1);
    },
    mode,
    isSimilarityMode,
    queryLabel,
    textQuery: text,
  };
};
