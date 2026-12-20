"use client";

import { PageHeader } from "@/components/page-header";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { useSelectedDatasets } from "@/features/datasets/hooks/use-selected-datasets";
import { SearchRow } from "@/features/me/components/search-lists";
import { useState } from "react";
import { useSearchHistory } from "../api";
import { EMPTY_FILTERS, useSearchActions } from "../hooks/use-search-actions";
import type { SearchRecord } from "../types";
import { GlobalSearchBar } from "./global-search-bar";
import { SearchTypeButtons } from "./search-types";

const LIST_LENGTH = 6;

function SearchesSection({ title, records }: { title: string; records: SearchRecord[] }) {
  if (!records.length) return null;
  return (
    <section>
      <h2 className="mb-1 px-2 text-xs font-medium text-muted-foreground">{title}</h2>
      <ul className="space-y-0.5">
        {records.map((record) => (
          <SearchRow key={record.id} record={record} />
        ))}
      </ul>
    </section>
  );
}

/** Search before a query: one box, a button per kind of search, and your saved and recent searches. */
export function SearchStart() {
  const { datasetIds, setDatasetIds } = useSelectedDatasets();
  const [exactMatch, setExactMatch] = useState(false);
  const [draft, setDraft] = useState("");
  const { search, openType, isSearching } = useSearchActions({
    query: "",
    datasetIds,
    filters: { ...EMPTY_FILTERS, exactMatch },
  });
  const { data: saved } = useSearchHistory(LIST_LENGTH, true, true);
  const { data: recent } = useSearchHistory(LIST_LENGTH * 4, true, false);
  // One row per query: narrowing a search records each step under the same words.
  const recentQueries = (recent?.data ?? [])
    .filter((record, index, all) => record.query && all.findIndex((other) => other.query === record.query) === index)
    .slice(0, LIST_LENGTH);

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col px-6 pb-10 pt-[14vh]">
      <PageHeader
        eyebrow="Search"
        actions={<DatasetSelect datasetIds={datasetIds} placeholder="All datasets" onChange={setDatasetIds} />}
      />
      <h1 className="mb-6 text-center text-2xl font-semibold tracking-tight text-foreground">Search your data</h1>
      <GlobalSearchBar
        query=""
        datasetIds={datasetIds}
        onDraftChange={setDraft}
        onSearch={(query) => query && search(query)}
        isSearching={isSearching}
        exactMatch={exactMatch}
        onExactMatchChange={setExactMatch}
        isStart
      />
      <div className="mt-4">
        <SearchTypeButtons onOpen={(lane) => openType(lane, draft)} />
      </div>
      <div className="mt-10 space-y-6">
        <SearchesSection title="Saved searches" records={saved?.data ?? []} />
        <SearchesSection title="Recent searches" records={recentQueries} />
      </div>
    </div>
  );
}
