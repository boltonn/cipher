"use client";

import { NAV } from "@/lib/nav";
import { cn } from "@/lib/utils";
import { Search } from "lucide-react";
import type { LanePage } from "../hooks/use-search-actions";
import type { LaneName, OverviewResponse } from "../types";

const PAGES = [...NAV.find.flatMap((item) => item.children ?? []), ...NAV.knowledge];

/** The kinds of search with a page of their own, in the sidebar's words and icons. */
const SEARCH_TYPES = (
  [
    ["text", "/search/text"],
    ["images", "/images"],
    ["faces", "/faces"],
    ["entities", "/entities"],
    ["events", "/events"],
  ] satisfies [LanePage, string][]
).flatMap(([lane, url]) => PAGES.filter((page) => page.url === url).map((page) => ({ lane, ...page })));

/** Start page: search only one kind; what's typed in the box goes along. */
export function SearchTypeButtons({ onOpen }: { onOpen: (lane: LanePage) => void }) {
  return (
    <nav aria-label="Search one type" className="flex flex-wrap items-center justify-center gap-2">
      <span className="mr-1 text-xs text-muted-foreground">Search only</span>
      {SEARCH_TYPES.map(({ lane, title, icon: Icon, blurb }) => (
        <button
          key={lane}
          type="button"
          title={blurb}
          onClick={() => onOpen(lane)}
          className="flex h-8 items-center gap-1.5 rounded-full border border-border px-3 text-xs text-foreground transition-colors hover:border-foreground/25 hover:bg-muted"
        >
          <Icon className="size-3.5 text-muted-foreground" /> {title}
        </button>
      ))}
    </nav>
  );
}

function countText(overview: OverviewResponse, lane: LaneName) {
  const { status, total, totalIsExact } = overview[lane];
  return status === "ok" ? `${total.toLocaleString()}${totalIsExact ? "" : "+"}` : null;
}

/** Results page: "All" is this page; the others open that type's page with the same search. */
export function SearchTypeTabs({ overview, onOpen }: { overview: OverviewResponse; onOpen: (lane: LanePage) => void }) {
  const tab = "flex h-9 shrink-0 items-center gap-1.5 border-b-2 px-3 text-sm transition-colors";
  return (
    <nav aria-label="Search one type" className="flex overflow-x-auto overflow-y-hidden border-b border-border">
      <span aria-current="page" className={cn(tab, "border-primary font-medium text-foreground")}>
        <Search className="size-3.5" /> All
      </span>
      {SEARCH_TYPES.filter(({ lane }) => overview[lane].status !== "empty").map(({ lane, title, icon: Icon }) => (
        <button
          key={lane}
          type="button"
          onClick={() => onOpen(lane)}
          className={cn(
            tab,
            "-mb-px border-transparent text-muted-foreground hover:border-border hover:text-foreground"
          )}
        >
          <Icon className="size-3.5" /> {title}
          <span className="text-xs tabular-nums text-muted-foreground">{countText(overview, lane)}</span>
        </button>
      ))}
    </nav>
  );
}
