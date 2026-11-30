"use client";

import { Pagination } from "@/components/pagination";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import {
  OUTLIER_SCORE,
  communityColor,
} from "@/features/graph/lib/build-overview-network";
import type { OverviewNode } from "@/features/graph/types";
import { cn } from "@/lib/utils";
import {
  ChevronDown,
  ChevronUp,
  ChevronsUpDown,
  Target,
  Spline,
  UsersRound,
} from "lucide-react";
import { useState } from "react";

type SortKey =
  | "name"
  | "community"
  | "importance"
  | "connections"
  | "sent"
  | "received"
  | "bridging"
  | "outlier";

const PAGE_SIZES = [25, 50, 100, 200];

const VALUE: Record<SortKey, (n: OverviewNode) => number | string> = {
  name: (n) => n.displayName.toLowerCase(),
  community: (n) => n.metrics.community,
  importance: (n) => n.metrics.pagerank,
  connections: (n) => n.metrics.degreeIn + n.metrics.degreeOut,
  sent: (n) => n.metrics.weightOut,
  received: (n) => n.metrics.weightIn,
  bridging: (n) => n.metrics.betweenness,
  outlier: (n) => n.metrics.anomalyScore,
};

const COLUMNS: {
  key: SortKey;
  label: string;
  numeric?: boolean;
  title?: string;
}[] = [
  { key: "name", label: "Name" },
  { key: "community", label: "Community" },
  {
    key: "importance",
    label: "Importance",
    numeric: true,
    title: "Rank by PageRank: 1 = most important",
  },
  {
    key: "connections",
    label: "Connections",
    numeric: true,
    title: "Distinct people and addresses emailed or emailed by",
  },
  { key: "sent", label: "Sent", numeric: true, title: "Emails sent" },
  {
    key: "received",
    label: "Received",
    numeric: true,
    title: "Emails received",
  },
  {
    key: "bridging",
    label: "Bridging",
    numeric: true,
    title: "How much it links otherwise separate parts (0 to 1)",
  },
  {
    key: "outlier",
    label: "Outlier score",
    numeric: true,
    title: "Model output: how unlike the rest it behaves (0 to 1)",
  },
];

interface OverviewTableProps {
  nodes: OverviewNode[];
  /** pagerank rank per node id, 1 = most important */
  importanceRank: Map<string, number>;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onSaveGroup: (ids: string[]) => void;
  onExplore: (ids: string[]) => void;
  /** add a relationship between two picked nodes */
  onConnect: (srcId: string, dstId: string) => void;
}

/** The whole dataset (or one community) as a sortable table of nodes and their metrics. */
export function OverviewTable({
  nodes,
  importanceRank,
  selectedId,
  onSelect,
  onSaveGroup,
  onExplore,
  onConnect,
}: OverviewTableProps) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({
    key: "importance",
    desc: true,
  });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [picked, setPicked] = useState<Set<string>>(new Set());

  const rows = nodes.toSorted((a, b) => {
    const x = VALUE[sort.key](a);
    const y = VALUE[sort.key](b);
    const order = x < y ? -1 : x > y ? 1 : 0;
    return sort.desc ? -order : order;
  });
  const pageRows = rows.slice((page - 1) * pageSize, page * pageSize);
  const pickedPeople = [...picked].filter(
    (id) => nodes.find((n) => n.id === id)?.entityType === "person"
  );
  const toggle = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allOnPage =
    pageRows.length > 0 && pageRows.every((n) => picked.has(n.id));
  const changeSort = (key: SortKey) => {
    setSort((prev) =>
      prev.key === key
        ? { key, desc: !prev.desc }
        : { key, desc: key !== "name" && key !== "community" }
    );
    setPage(1);
  };

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex min-h-8 items-center gap-2 text-xs text-muted-foreground">
        {picked.size > 0 ? (
          <>
            <span className="font-medium text-foreground">
              {picked.size.toLocaleString()} picked
            </span>
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5 text-xs"
              disabled={pickedPeople.length === 0}
              onClick={() => onSaveGroup(pickedPeople)}
            >
              <UsersRound size={12} /> Save as group
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5 text-xs"
              onClick={() => onExplore([...picked])}
            >
              <Target size={12} /> Use as seeds
            </Button>
            {picked.size === 2 && (
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1.5 text-xs"
                onClick={() => {
                  const [a, b] = [...picked];
                  onConnect(a, b);
                }}
              >
                <Spline size={12} /> Connect these two
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              className="h-7 text-xs"
              onClick={() => setPicked(new Set())}
            >
              Clear
            </Button>
          </>
        ) : (
          <span>
            {nodes.length.toLocaleString()} nodes. Tick rows to save them as a
            group or use them as seeds; click a row to inspect it.
          </span>
        )}
      </div>
      <div className="min-h-0 overflow-auto rounded-xl border border-border">
        <Table>
          <TableHeader className="sticky top-0 z-10 bg-card">
            <TableRow>
              <TableHead className="w-10">
                <Checkbox
                  aria-label="Pick every row on this page"
                  checked={allOnPage}
                  onCheckedChange={(on) =>
                    setPicked((prev) => {
                      const next = new Set(prev);
                      for (const n of pageRows) {
                        if (on) next.add(n.id);
                        else next.delete(n.id);
                      }
                      return next;
                    })
                  }
                />
              </TableHead>
              {COLUMNS.map((column) => {
                const active = sort.key === column.key;
                const Icon = !active
                  ? ChevronsUpDown
                  : sort.desc
                    ? ChevronDown
                    : ChevronUp;
                return (
                  <TableHead
                    key={column.key}
                    title={column.title}
                    className={cn(column.numeric && "text-right")}
                  >
                    <button
                      type="button"
                      onClick={() => changeSort(column.key)}
                      className={cn(
                        "inline-flex items-center gap-1 hover:text-foreground",
                        active ? "text-foreground" : "text-muted-foreground"
                      )}
                    >
                      {column.label}
                      <Icon size={12} className={active ? "" : "opacity-40"} />
                    </button>
                  </TableHead>
                );
              })}
            </TableRow>
          </TableHeader>
          <TableBody>
            {pageRows.map((n) => {
              const meta = ENTITY_TYPE_META[n.entityType];
              const m = n.metrics;
              return (
                <TableRow
                  key={n.id}
                  onClick={() => onSelect(n.id)}
                  className={cn(
                    "cursor-pointer text-xs",
                    selectedId === n.id && "bg-primary/10"
                  )}
                >
                  <TableCell onClick={(e) => e.stopPropagation()}>
                    <Checkbox
                      aria-label={`Pick ${n.displayName}`}
                      checked={picked.has(n.id)}
                      onCheckedChange={() => toggle(n.id)}
                    />
                  </TableCell>
                  <TableCell className="max-w-64">
                    <span className="flex items-center gap-2">
                      <meta.Icon
                        size={13}
                        className={cn("shrink-0", meta.textClass)}
                      />
                      <span className="truncate font-medium text-foreground">
                        {n.displayName}
                      </span>
                    </span>
                  </TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-1.5 text-annotation">
                      <span
                        className="size-2 rounded-full"
                        style={{ background: communityColor(m.community) }}
                      />
                      {m.community}
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    #{importanceRank.get(n.id)?.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {(m.degreeIn + m.degreeOut).toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.weightOut.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.weightIn.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.betweenness.toFixed(2)}
                  </TableCell>
                  <TableCell
                    className={cn(
                      "text-right tabular-nums",
                      m.anomalyScore >= OUTLIER_SCORE
                        ? "font-semibold text-annotation"
                        : "text-muted-foreground"
                    )}
                  >
                    {m.isPeripheral ? "—" : m.anomalyScore.toFixed(2)}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={rows.length}
        itemsPerPage={pageSize}
        onPageChange={setPage}
        pageSize={pageSize}
        pageSizeOptions={PAGE_SIZES}
        onPageSizeChange={(size) => {
          setPageSize(size);
          setPage(1);
        }}
        className="shrink-0"
      />
    </div>
  );
}
