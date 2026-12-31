"use client";

import { FilterBar, FilterPill, FilterTree, treeSummary, type FilterTreeSelection } from "@/components/filter-group";
import { PageError } from "@/components/page-loading";
import { SearchBarShell } from "@/components/search-bar-shell";
import { SearchInput } from "@/components/search-input";
import { Skeleton } from "@/components/ui/skeleton";
import { useEnrichmentConfig } from "@/features/datasets/api";
import { metaFor } from "@/features/datasets/enrichment-steps";
import type { Filetype } from "@/features/docs/api";
import { useFiletypes } from "@/features/docs/hooks/use-filetypes";
import { FiletypeGroupIcon, filetypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { filetypeGroupLabel, filetypeLabel } from "@/features/files/lib/filetype-tree";
import { cn } from "@/lib/utils";
import { Search } from "lucide-react";
import { useState } from "react";

const GRID =
  "grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-x-4 @2xl:grid-cols-[minmax(0,1.1fr)_7.5rem_minmax(0,1.2fr)_minmax(0,2.4fr)]";
const WIDE_ONLY = "@max-2xl:hidden";
const NOTHING: FilterTreeSelection = { groups: [], items: [] };

/**
 * Every file type staging can identify, with the analytics that read it, to search and filter. The page or window it is
 * in scrolls, with the search kept in view.
 */
export function FiletypeRegistry({ surface = "bg-background" }: { /** What is behind it. */ surface?: string }) {
  const { data, isError, refetch } = useFiletypes();
  const { data: config } = useEnrichmentConfig();
  const [query, setQuery] = useState("");
  const [selection, setSelection] = useState(NOTHING);

  if (isError) return <PageError title="Couldn't load the file types" onRetry={() => refetch()} />;
  if (!data) return <Skeleton className="h-96 rounded-lg" aria-label="Loading the file types" />;

  const counts = new Map<string, number>();
  for (const { filetypeGroup } of data) counts.set(filetypeGroup, (counts.get(filetypeGroup) ?? 0) + 1);
  const nodes = [...counts]
    .toSorted((a, b) => b[1] - a[1])
    .map(([value, count]) => ({ value, label: filetypeGroupLabel(value), Icon: filetypeGroupIcon(value), count }));

  /** The analytics that read it without any setting changed. */
  const readBy = ({ filetype, filetypeGroup }: Filetype) =>
    (config?.pipelineOrder ?? [])
      .filter((type) => {
        const reads = config?.defaultFiles[type];
        return (
          !!reads &&
          !reads.excludeFiletypes.includes(filetype) &&
          (reads.filetypes.includes(filetype) || reads.filetypeGroups.includes(filetypeGroup))
        );
      })
      .map((type) => metaFor(type).label);

  const wanted = query.trim().toLowerCase().replace(/^\./, "");
  const shown = data
    .filter(
      ({ filetype, filetypeGroup, mimeType, extensions }) =>
        (!selection.groups.length || selection.groups.includes(filetypeGroup)) &&
        [filetype, mimeType ?? "", ...extensions].some((text) => text.toLowerCase().includes(wanted))
    )
    .map((item) => ({ ...item, readers: readBy(item) }))
    .toSorted((a, b) => b.readers.length - a.readers.length);

  return (
    <div className="@container">
      <div className={cn("sticky top-0 z-10 pt-3", surface)}>
        <FilterBar className="mb-3">
          <SearchBarShell isActive={false} icon={<Search className="size-3.5" />} className="w-72">
            <SearchInput
              value={query}
              onSearch={setQuery}
              placeholder="Search a type or extension"
              ariaLabel="Search file types"
              historyKey={false}
            />
          </SearchBarShell>
          <FilterPill menu label="Group" summary={treeSummary(nodes, selection)} onClear={() => setSelection(NOTHING)}>
            <FilterTree nodes={nodes} selection={selection} onChange={setSelection} />
          </FilterPill>
          <p className="ml-auto text-xs text-muted-foreground tabular-nums">
            {shown.length === data.length
              ? `${data.length} file types`
              : `${shown.length} of ${data.length} file types`}
          </p>
        </FilterBar>
        <div
          className={`${GRID} rounded-t-lg border border-border bg-muted/30 px-4 py-2 text-[11px] font-medium text-muted-foreground`}
        >
          <span>Type</span>
          <span className={WIDE_ONLY}>Group</span>
          <span>Extensions</span>
          <span className={WIDE_ONLY}>Read by</span>
        </div>
      </div>
      <ul className="divide-y divide-border/50 rounded-b-lg border border-t-0 border-border text-sm">
        {shown.map((item) => {
          const readers = item.readers.join(", ");
          return (
            <li key={item.filetype} className={`${GRID} items-center px-4 py-2`}>
              <span className="flex min-w-0 items-center gap-2 font-medium text-foreground" title={item.mimeType ?? ""}>
                <FiletypeGroupIcon
                  filetypeGroup={item.filetypeGroup}
                  className="size-3.5 shrink-0 text-muted-foreground"
                />
                <span className="truncate">{filetypeLabel(item.filetype)}</span>
              </span>
              <span className={`${WIDE_ONLY} truncate text-muted-foreground`}>
                {filetypeGroupLabel(item.filetypeGroup)}
              </span>
              <span className="truncate font-mono text-xs text-muted-foreground">
                {item.extensions.map((extension) => `.${extension}`).join(" ")}
              </span>
              <span className={`${WIDE_ONLY} truncate text-muted-foreground`} title={readers}>
                {readers || "Listed and searchable by name only"}
              </span>
            </li>
          );
        })}
        {!shown.length && <li className="px-4 py-8 text-center text-muted-foreground">No file type matches</li>}
      </ul>
    </div>
  );
}
