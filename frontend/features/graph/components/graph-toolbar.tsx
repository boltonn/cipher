"use client";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { TooltipProvider } from "@/components/ui/tooltip";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import {
  CONTROL_HEIGHT,
  InfoHint,
  ToolButton,
} from "@/features/graph/components/graph-controls";
import { useDebounce } from "@/hooks/use-debounce";
import { cn } from "@/lib/utils";
import {
  BoxSelect,
  CalendarRange,
  Download,
  MoreHorizontal,
  RotateCcw,
  Route,
  Table2,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";

interface GraphToolbarProps {
  datasetIds: string[];
  pathMode: boolean;
  onTogglePathMode: () => void;
  pathAnchorCount: number;
  onExportPng: () => void;
  /** select every node on screen (Ctrl+A) */
  onSelectAll: () => void;
  timeBarOpen: boolean;
  /** a date window is applied */
  timeFiltered: boolean;
  onToggleTimeBar: () => void;
  onAddSeed: (id: string) => void;
  /** open the entities table to pick several starting points */
  onBrowse: () => void;
  /** label null = its name hasn't arrived yet */
  seeds: { id: string; label: string | null }[];
  onRemoveSeed: (id: string) => void;
  onSelectSeed: (id: string) => void;
  onHighlightChange: (q: string) => void;
  onReset: () => void;
  visibleNodeCount: number;
  nodeCount: number;
  edgeCount: number;
  visibleEdgeCount: number;
  truncatedCount: number;
}

/** The explore view's top bar: find and starting points, counts, tools. Display settings live in the side panel. */
export function GraphToolbar(props: GraphToolbarProps) {
  const [q, setQ] = useState("");
  const debouncedQ = useDebounce(q, 350);
  const { onHighlightChange } = props;

  // Canvas node-highlight follows the debounced query, not every keystroke.
  useEffect(() => {
    onHighlightChange(debouncedQ);
  }, [debouncedQ, onHighlightChange]);

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-2">
        <EntityPicker
          className={cn(CONTROL_HEIGHT, "w-72 rounded-md")}
          datasetIds={props.datasetIds}
          disabled={props.datasetIds.length === 0}
          placeholder={
            props.datasetIds.length > 0
              ? "Add a person, organization, address…"
              : "Pick datasets above first"
          }
          onSelect={(entityId) => props.onAddSeed(entityId)}
          onQueryChange={setQ}
        />
        <ToolButton
          icon={Table2}
          label="Browse"
          onClick={props.onBrowse}
          info="Pick starting points from the entities table, with the same search and filters as the Entities page."
        />
        {props.seeds.map((seed) => (
          <span
            key={seed.id}
            className="flex h-7 items-center overflow-hidden rounded-full border border-primary/40 bg-primary/10 text-xs"
          >
            <button
              type="button"
              onClick={() => props.onSelectSeed(seed.id)}
              title="A starting point: its connections are drawn around it"
              className="max-w-48 truncate pl-2.5 pr-1.5 text-foreground hover:text-primary"
            >
              {seed.label ?? (
                <Skeleton className="my-1 h-3 w-20 rounded-full" />
              )}
            </button>
            <button
              type="button"
              aria-label={`Remove ${seed.label ?? "starting point"}`}
              onClick={() => props.onRemoveSeed(seed.id)}
              className="flex h-full items-center pr-2 text-muted-foreground hover:text-destructive"
            >
              <X size={12} />
            </button>
          </span>
        ))}
        <GraphCounts {...props} />
        <ToolButton
          icon={Route}
          label={
            props.pathMode
              ? props.pathAnchorCount === 0
                ? "Pick 2 nodes"
                : props.pathAnchorCount === 1
                  ? "Pick 1 more"
                  : "Path shown"
              : "Find path"
          }
          active={props.pathMode}
          onClick={props.onTogglePathMode}
          info="Click two nodes to highlight the shortest chain of relationships between them."
        />
        <ToolButton
          icon={CalendarRange}
          label="Timeline"
          active={props.timeBarOpen || props.timeFiltered}
          onClick={props.onToggleTimeBar}
          info="A chart of when relationships were active. Drag across it to keep only what happened in that window."
        />
        <MoreMenu {...props} />
      </div>
    </TooltipProvider>
  );
}

function GraphCounts({
  truncatedCount,
  visibleNodeCount,
  nodeCount,
  visibleEdgeCount,
  edgeCount,
}: GraphToolbarProps) {
  return (
    <span className="ml-auto flex items-center gap-1.5 pr-1 text-[11px] text-muted-foreground">
      {truncatedCount > 0 && (
        <span className="flex items-center gap-1">
          {truncatedCount} capped
          <InfoHint text="These nodes have more connections than are drawn; only their strongest are shown. Select one to see how many." />
          ·
        </span>
      )}
      {visibleNodeCount === nodeCount
        ? nodeCount
        : `${visibleNodeCount} of ${nodeCount}`}{" "}
      nodes ·{" "}
      {visibleEdgeCount === edgeCount
        ? edgeCount
        : `${visibleEdgeCount} of ${edgeCount}`}{" "}
      edges
    </span>
  );
}

function MoreMenu({ onExportPng, onReset, onSelectAll }: GraphToolbarProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          aria-label="More actions"
          className={cn(CONTROL_HEIGHT, "px-2")}
        >
          <MoreHorizontal size={14} />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuItem onSelect={onSelectAll} className="text-xs">
          <BoxSelect size={13} /> Select all visible nodes
          <span className="ml-auto text-[11px] text-muted-foreground">
            Ctrl+A
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onExportPng} className="text-xs">
          <Download size={13} /> Download as image (PNG)
        </DropdownMenuItem>
        <DropdownMenuItem
          onSelect={onReset}
          className="text-xs text-destructive"
        >
          <RotateCcw size={13} /> Clear the graph
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
