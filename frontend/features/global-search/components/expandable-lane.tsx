"use client";

import { Button } from "@/components/ui/button";
import { ChevronDown, ChevronUp, Loader2 } from "lucide-react";
import { useState } from "react";
import { useFullLane } from "../api";
import type { ExpandableLanes, Lane } from "../types";
import { LaneSection } from "./lane-section";

interface ExpandableLaneProps<K extends keyof ExpandableLanes> {
  searchId: string;
  name: K;
  title: string;
  icon: React.ReactNode;
  /** The preview that came with the results. */
  lane: Lane<ExpandableLanes[K]>;
  renderItem: (item: ExpandableLanes[K]) => React.ReactNode;
}

/** A lane with no page of its own: "Show all" lists the rest in place. */
export function ExpandableLane<K extends keyof ExpandableLanes>({
  searchId,
  name,
  title,
  icon,
  lane,
  renderItem,
}: ExpandableLaneProps<K>) {
  const [isExpanded, setIsExpanded] = useState(false);
  const { data, isFetching, isError, hasNextPage, fetchNextPage } = useFullLane(searchId, name, isExpanded);
  const hasMore = lane.status === "ok" && (!lane.totalIsExact || lane.total > lane.items.length);
  const items = (isExpanded && data?.pages.flatMap((page) => page.items)) || lane.items;

  return (
    <LaneSection
      title={title}
      icon={icon}
      lane={lane}
      action={
        hasMore && (
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto h-7 gap-1 text-xs"
            aria-expanded={isExpanded}
            onClick={() => setIsExpanded(!isExpanded)}
          >
            {isExpanded ? "Show fewer" : "Show all"}
            {isExpanded ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
          </Button>
        )
      }
    >
      <div className="max-h-96 space-y-0.5 overflow-y-auto">
        {items.map(renderItem)}
        {isExpanded && isError && (
          <p className="px-2 py-1.5 text-xs text-muted-foreground">The rest couldn’t be loaded.</p>
        )}
        {isExpanded && (isFetching || hasNextPage) && (
          <Button
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 text-xs"
            disabled={isFetching}
            onClick={() => fetchNextPage()}
          >
            {isFetching && <Loader2 className="size-3.5 animate-spin" />}
            {isFetching ? "Loading…" : "Show more"}
          </Button>
        )}
      </div>
    </LaneSection>
  );
}
