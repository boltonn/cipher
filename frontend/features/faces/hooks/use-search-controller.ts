"use client";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { useDiscoverableMatches } from "@/features/datasets/hooks/use-discoverable-matches";
import { facesService } from "@/features/faces/api";
import {
  DEFAULT_MIN_SIMILARITY,
  type FaceSimilaritySearchParameters,
  type PaginatedFacesResponse,
  type PaginatedFaceSimilarityResponse,
} from "@/features/faces/types";
import { readHandoff } from "@/features/global-search/handoff";
import { PaginationModeType } from "@/types/common";
import { usePageNumber } from "@/hooks/use-fit-page";
import { useInfiniteQuery, useQuery, type InfiniteData } from "@tanstack/react-query";
import { useMemo, useState } from "react";

/** Most faces one bulk action takes (the API's `faceIds` cap). */
export const MAX_BULK_FACES = 1000;
const MAX_PAGE_SIZE = 100;

export type FaceFilters = Omit<FaceSimilaritySearchParameters, "page">;

type FaceSearchKey = [string, string, { queryFace: string | undefined; similarId: string | null } & FaceFilters];

type FaceSearchKeyPaginated = [
  string,
  string,
  "paginated",
  number,
  { queryFace: string | undefined; similarId: string | null } & FaceFilters,
];

type FaceQueryResponse = PaginatedFacesResponse | PaginatedFaceSimilarityResponse;

export const useSearchController = (
  mode: PaginationModeType = "infinite",
  {
    initialSimilarId = null,
    pageSize,
  }: {
    initialSimilarId?: string | null;
    /** Paged mode: how many fit on screen (undefined until measured, which holds the query). */
    pageSize?: number;
  } = {}
) => {
  // "See all" from global search: the people it found, or the face picked from a photo there, in its datasets.
  const [handoff] = useState(() => (initialSimilarId ? null : readHandoff("faces")));
  // A face chosen from an uploaded photo (via /faces/detect, possibly after
  // the caller picked among several detected faces) drives the search by
  // its embedding; queryLabel is just for display (e.g. the filename).
  const [queryEmbedding, setQueryEmbedding] = useState<number[] | null>(() => handoff?.face?.embedding ?? null);
  const [queryLabel, setQueryLabel] = useState<string | undefined>(() => handoff?.face?.label);
  const [similarId, setSimilarId] = useState<string | null>(initialSimilarId);
  const [page, setPage] = usePageNumber(pageSize);

  const scope = useDatasetScope(handoff?.datasetIds, { startWithAll: !!initialSimilarId });
  const datasetIds = scope.datasetIds;
  const [ownFilters, setFilters] = useState<FaceFilters>({
    sortOrder: "desc",
    limit: 24,
    minSimilarity: DEFAULT_MIN_SIMILARITY,
    personIds: handoff?.personIds?.length ? handoff.personIds : undefined,
  });
  const filters = useMemo<FaceFilters>(
    () => ({ ...ownFilters, datasets: datasetIds.length ? datasetIds : undefined }),
    [ownFilters, datasetIds]
  );

  const isSimilarityMode = !!(queryEmbedding || similarId);
  // Two faces from one photo share its filename, so results are cached by the face itself.
  const queryFace = queryEmbedding?.slice(0, 4).join();

  const runQuery = (currentPage: number, limit = filters.limit, datasets = filters.datasets) => {
    const currentParams: FaceSimilaritySearchParameters = {
      ...filters,
      datasets: datasets?.length ? datasets : undefined,
      limit,
      page: currentPage,
      // minSimilarity only makes sense once there's a query face to rank against
      minSimilarity: isSimilarityMode ? filters.minSimilarity : undefined,
    };
    if (queryEmbedding) return facesService.searchByEmbedding(queryEmbedding, currentParams);
    if (similarId) return facesService.searchById(similarId, currentParams);
    return facesService.search(currentParams);
  };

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
  } = useInfiniteQuery<FaceQueryResponse, Error, InfiniteData<FaceQueryResponse>, FaceSearchKey, number>({
    queryKey: ["faces", "search", { queryFace, similarId, ...filters }],
    queryFn: ({ pageParam = 1 }) => runQuery(pageParam),
    initialPageParam: 1,
    getNextPageParam: (lastPage) => (lastPage.hasMore ? lastPage.page + 1 : undefined),
    getPreviousPageParam: (firstPage) => (firstPage.page > 1 ? firstPage.page - 1 : undefined),
    enabled: mode === "infinite" && !scope.isPending,
  });

  const {
    data: paginatedData,
    isPending: paginatedIsPending,
    isLoading: paginatedIsLoading,
    isFetching: paginatedIsFetching,
    error: paginatedError,
  } = useQuery<FaceQueryResponse, Error>({
    queryKey: [
      "faces",
      "search",
      "paginated",
      page,
      { queryFace, similarId, ...filters, limit: pageSize ?? filters.limit },
    ] as FaceSearchKeyPaginated,
    queryFn: () => runQuery(page, pageSize),
    enabled: mode === "normal" && pageSize !== undefined && !scope.isPending,
  });

  // Discoverable datasets the reader can't open that hold a face like the query face (after the results load).
  const discoverable = useDiscoverableMatches({
    queryKey: ["faces", { queryFace, similarId, ...filters }],
    queryFn: () =>
      facesService.searchDiscoverable(queryEmbedding ? { embedding: queryEmbedding } : { faceId: similarId ?? "" }, {
        ...filters,
        page: 1,
      }),
    canCheck: isSimilarityMode && (mode === "infinite" ? !!infiniteData : !!paginatedData),
  });

  // The same search across every dataset, so a narrow selection doesn't read as "no more matches anywhere".
  const { data: everywhere } = useQuery({
    queryKey: ["faces", "search", "everywhere", { queryFace, similarId, ...ownFilters }],
    queryFn: () => runQuery(1, 1, []),
    enabled: isSimilarityMode && datasetIds.length > 0,
  });
  const total = mode === "infinite" ? infiniteData?.pages[0]?.total : paginatedData?.total;
  const elsewhereCount =
    datasetIds.length && everywhere && total != null ? Math.max(0, (everywhere.total ?? 0) - total) : 0;

  // Every result id of the current search (not just the loaded pages), for "select all".
  const fetchAllIds = async () => {
    const ids: string[] = [];
    for (let p = 1; ids.length < MAX_BULK_FACES; p++) {
      const result = await runQuery(p, MAX_PAGE_SIZE);
      ids.push(...result.data.map((face) => face.id));
      if (!result.hasMore) break;
    }
    return ids.slice(0, MAX_BULK_FACES);
  };

  const currentPage = useMemo(() => {
    if (mode === "infinite") {
      if (!infiniteData) return 1;
      return infiniteData.pageParams[infiniteData.pageParams.length - 1] as number;
    }
    return page;
  }, [mode, infiniteData, page]);

  // Stable identity: these flow down as props to every memoized FaceCard, so a
  // fresh object each render would defeat the memo and re-render the whole grid.
  const actions = useMemo(
    () => ({
      handleEmbeddingSelected: (embedding: number[], label?: string) => {
        setQueryEmbedding(embedding);
        setQueryLabel(label);
        setSimilarId(null);
        setPage(1);
      },
      handleSimilar: (faceId: string) => {
        setSimilarId(faceId);
        setQueryEmbedding(null);
        setQueryLabel(undefined);
        setPage(1);
      },
      clearSimilar: () => {
        setSimilarId(null);
        setQueryEmbedding(null);
        setQueryLabel(undefined);
        setPage(1);
      },
      handlePageChange: (newPage: number) => {
        setPage(newPage);
      },
    }),
    [setPage]
  );

  return {
    data: mode === "infinite" ? infiniteData : undefined,
    paginatedData: mode === "normal" ? paginatedData : undefined,

    isPending: mode === "infinite" ? infiniteIsPending : paginatedIsPending,
    isLoading: mode === "infinite" ? infiniteIsLoading : paginatedIsLoading,
    isFetching: mode === "infinite" ? infiniteIsFetching : paginatedIsFetching,

    fetchNextPage,
    fetchPreviousPage,
    hasNextPage,
    hasPreviousPage,
    isFetchingNextPage,
    isFetchingPreviousPage,

    error: mode === "infinite" ? infiniteError : paginatedError,

    actions,
    fetchAllIds,
    currentPage,
    filters,
    setFilters,
    setDatasetIds: (ids: string[]) => {
      scope.setDatasetIds(ids);
      setPage(1);
    },
    elsewhereCount,
    queryFace,
    similarId,
    queryLabel,
    isSimilarityMode,
    mode,
    discoverable,
  };
};
