"use client";

import { PageHeader } from "@/components/page-header";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { Search } from "lucide-react";
import { GlobalSearchBar } from "./global-search-bar";

interface SearchLayoutProps {
  query: string;
  datasetIds: string[];
  onDatasetIdsChange: (datasetIds: string[]) => void;
  onSearch: (query: string) => void;
  isSearching: boolean;
  exactMatch: boolean;
  onExactMatchChange: (exactMatch: boolean) => void;
  /** Header readout, e.g. the result timing. */
  value: React.ReactNode;
  filterChips?: React.ReactNode;
  /** Under the box: the kinds of search, e.g. `SearchTypeTabs`. */
  tabs?: React.ReactNode;
  /** Extra header actions next to the dataset picker, e.g. saving the search. */
  headerActions?: React.ReactNode;
  children: React.ReactNode;
}

/** Frame of the results page: header + dataset, the one search box, filters, then the body. */
export function SearchLayout({
  query,
  datasetIds,
  onDatasetIdsChange,
  onSearch,
  isSearching,
  exactMatch,
  onExactMatchChange,
  value,
  filterChips,
  tabs,
  headerActions,
  children,
}: SearchLayoutProps) {
  return (
    <div className="mx-auto flex w-full max-w-400 flex-col px-6 pb-10 pt-5">
      <PageHeader
        eyebrow="Search"
        icon={<Search size={10} className="text-primary/50" />}
        value={value}
        actions={
          <div className="flex items-center gap-2">
            {headerActions}
            <DatasetSelect datasetIds={datasetIds} placeholder="All datasets" onChange={onDatasetIdsChange} />
          </div>
        }
      />
      <div className="mt-4 space-y-2">
        <GlobalSearchBar
          query={query}
          datasetIds={datasetIds}
          onSearch={onSearch}
          isSearching={isSearching}
          exactMatch={exactMatch}
          onExactMatchChange={onExactMatchChange}
        />
        {tabs}
        {filterChips}
      </div>
      <div className="mt-4">{children}</div>
    </div>
  );
}
