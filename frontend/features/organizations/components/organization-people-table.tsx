"use client";

import { DataTable } from "@/components/data-table/data-table";
import type { DataTableColumn, DataTableFilters, DataTableSortOrder } from "@/components/data-table/types";
import { Badge } from "@/components/ui/badge";
import { useOntology } from "@/features/entities/hooks/use-entities";
import type { OntologyRelationship, OntologySource } from "@/features/entities/types";
import { personOrganizationRelationships } from "@/features/organizations/components/relationship-filter";
import type { OrganizationPerson, RelationshipSource } from "@/features/organizations/types";
import { cn, humanize } from "@/lib/utils";
import { BadgeCheck, MoveRight, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { below, PEOPLE_DRAG_TYPE, type OrgIndex } from "@/features/organizations/components/org-chart";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { entityLabel } from "@/features/entities/lib/entity-label";

const label = (value: string) => humanize(value);

const formatDate = (value: string | null) =>
  value
    ? new Date(value).toLocaleDateString("en-US", {
        year: "numeric",
        month: "short",
      })
    : "—";

/** Title words that say nothing about where someone sits ("Assistant", "Coach"). */
const TITLE_WORDS = new Set([
  "assistant",
  "associate",
  "senior",
  "junior",
  "head",
  "chief",
  "lead",
  "deputy",
  "director",
  "manager",
  "coordinator",
  "coach",
  "officer",
  "president",
  "vice",
  "intern",
  "staff",
  "member",
  "specialist",
]);
const words = (value: string | null) =>
  new Set(
    (value ?? "")
      .toLowerCase()
      .replace(/[’']s\b/g, "")
      .split(/[^a-z0-9]+/)
      .filter((w) => w.length > 3)
  );

/**
 * Sub-organizations of the row's organization whose own name words (beyond its parent's) share a word with
 * the role: "Assistant Soccer Coach" at Rowan University -> Rowan Mens Soccer. A hint, never applied.
 */
function roleHints(chart: OrgIndex, row: OrganizationPerson): { id: string; name: string }[] {
  const role = [...words(row.role)].filter((w) => !TITLE_WORDS.has(w));
  if (!role.length) return [];
  const own = words(row.unit.displayName);
  return [...below(chart, row.unit.id)]
    .map((id) => chart.byId.get(id))
    .filter((node) => node !== undefined)
    .filter((node) => [...words(node.entity.displayName)].some((w) => !own.has(w) && role.includes(w)))
    .map((node) => ({ id: node.entity.id, name: entityLabel(node.entity.displayName) }));
}

/** The chart's organizations top-down, each followed by its sub-organizations (the indented menu order). */
function chartOrder(chart: OrgIndex) {
  const roots = [...chart.byId.values()].filter((node) => !node.parentId || !chart.byId.has(node.parentId));
  const out: typeof roots = [];
  const walk = (node: (typeof roots)[number]) => {
    out.push(node);
    (chart.children.get(node.entity.id) ?? []).forEach(walk);
  };
  roots.forEach(walk);
  return out;
}

/** Where one link can move: every organization in the chart but its own. */
function MoveMenu({
  chart,
  currentId,
  label,
  hints = [],
  role,
  onMove,
}: {
  chart: OrgIndex;
  currentId: string | null;
  label: string;
  /** Sub-organizations the role matches, listed first and drawn as the trigger. */
  hints?: { id: string; name: string }[];
  role?: string | null;
  onMove: (organizationId: string) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          onClick={(ev) => ev.stopPropagation()}
          className={cn(
            "h-6 gap-1 px-1.5 text-[11px]",
            hints.length
              ? "border border-annotation/40 bg-annotation/10 text-annotation hover:bg-annotation/20"
              : "text-muted-foreground hover:text-foreground"
          )}
        >
          <MoveRight size={11} /> {hints.length ? `${hints.length} match the role` : label}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-80 w-72 overflow-y-auto" onClick={(ev) => ev.stopPropagation()}>
        {hints.length > 0 && (
          <>
            <DropdownMenuLabel className="text-xs font-normal text-annotation">
              Matches the role{role ? ` “${role}”` : ""}
            </DropdownMenuLabel>
            {hints.map((hint) => (
              <DropdownMenuItem key={hint.id} onSelect={() => onMove(hint.id)}>
                <span className="truncate">{hint.name}</span>
              </DropdownMenuItem>
            ))}
          </>
        )}
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Move to</DropdownMenuLabel>
        {chartOrder(chart).map((node) => (
          <DropdownMenuItem
            key={node.entity.id}
            disabled={node.entity.id === currentId}
            onSelect={() => onMove(node.entity.id)}
            style={{ paddingLeft: `${0.5 + ((chart.depth.get(node.entity.id) ?? 1) - 1) * 0.75}rem` }}
          >
            <span className="truncate">{entityLabel(node.entity.displayName)}</span>
            {node.entity.id === currentId && <span className="ml-auto text-[11px] text-muted-foreground">now</span>}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function columns(
  onSelectUnit: (id: string) => void,
  relationships: OntologyRelationship[],
  sources: OntologySource<RelationshipSource>[],
  move: {
    chart: OrgIndex;
    checked: Set<string>;
    onCheck: (id: string) => void;
    onMove: (relationshipIds: string[], organizationId: string) => void;
  } | null
): DataTableColumn<OrganizationPerson>[] {
  const sourceOf = (value: RelationshipSource) => sources.find((item) => item.source === value);
  const select: DataTableColumn<OrganizationPerson>[] = move
    ? [
        {
          key: "select",
          header: "",
          type: "text",
          width: "28px",
          render: (row) => (
            <Checkbox
              checked={move.checked.has(row.relationshipId)}
              onClick={(ev) => ev.stopPropagation()}
              onCheckedChange={() => move.onCheck(row.relationshipId)}
              aria-label={`Select ${entityLabel(row.person.displayName)}`}
            />
          ),
        },
      ]
    : [];
  return [
    ...select,
    {
      key: "displayName",
      header: "Person",
      type: "text",
      sortable: true,
      filterable: true,
      width: "2fr",
      render: (row) => (
        <Link
          href={`/entities/${row.person.id}`}
          onClick={(ev) => ev.stopPropagation()}
          draggable={Boolean(move)}
          onDragStart={(ev) => {
            const ids = move?.checked.has(row.relationshipId) ? [...move.checked] : [row.relationshipId];
            ev.dataTransfer.setData(PEOPLE_DRAG_TYPE, ids.join(","));
            ev.dataTransfer.effectAllowed = "move";
          }}
          title={move ? "Drag onto an organization in the chart to move" : undefined}
          className="flex min-w-0 items-center gap-1.5 font-medium text-foreground hover:text-primary"
        >
          <span className="truncate">{entityLabel(row.person.displayName)}</span>
          {row.person.isVerified && <BadgeCheck size={13} className="shrink-0 text-primary" />}
        </Link>
      ),
    },
    {
      key: "role",
      header: "Role",
      type: "text",
      sortable: true,
      filterable: true,
      width: "1.6fr",
      render: (row) =>
        row.role ? <span className="truncate">{row.role}</span> : <span className="text-muted-foreground">—</span>,
    },
    {
      key: "unit",
      header: "Organization",
      type: "text",
      sortable: true,
      filterable: true,
      width: "1.6fr",
      render: (row) => (
        <button
          type="button"
          onClick={(ev) => {
            ev.stopPropagation();
            onSelectUnit(row.unit.id);
          }}
          className="truncate text-left hover:text-primary hover:underline"
        >
          {entityLabel(row.unit.displayName)}
        </button>
      ),
    },
    ...(move
      ? [
          {
            key: "move",
            header: "",
            type: "text",
            width: "1.6fr",
            render: (row: OrganizationPerson) => {
              const hints = roleHints(move.chart, row);
              return (
                <span className="flex min-w-0 items-center justify-end gap-1">
                  {hints.length === 1 ? (
                    <>
                      <button
                        type="button"
                        onClick={(ev) => {
                          ev.stopPropagation();
                          move.onMove([row.relationshipId], hints[0].id);
                        }}
                        title={`The role “${row.role}” matches ${hints[0].name}: move there`}
                        className="min-w-0 truncate rounded border border-annotation/40 bg-annotation/10 px-1.5 text-[11px] text-annotation hover:bg-annotation/20"
                      >
                        Move to {hints[0].name}?
                      </button>
                      <MoveMenu
                        chart={move.chart}
                        currentId={row.unit.id}
                        label="Move"
                        onMove={(organizationId) => move.onMove([row.relationshipId], organizationId)}
                      />
                    </>
                  ) : (
                    <MoveMenu
                      chart={move.chart}
                      currentId={row.unit.id}
                      label="Move"
                      hints={hints}
                      role={row.role}
                      onMove={(organizationId) => move.onMove([row.relationshipId], organizationId)}
                    />
                  )}
                </span>
              );
            },
          } satisfies DataTableColumn<OrganizationPerson>,
        ]
      : []),
    {
      key: "relationshipType",
      header: "Relationship",
      type: "enum",
      sortable: true,
      filterable: true,
      width: "1.2fr",
      enumOptions: relationships.map((rel) => ({ value: rel.relationshipType, label: rel.label })),
      render: (row) => (
        <Badge
          variant="outline"
          className={cn(
            "h-5 px-1.5 text-[11px] font-normal",
            row.affiliation === "member"
              ? "border-primary/30 bg-primary/10 text-primary"
              : "border-border bg-muted/40 text-muted-foreground"
          )}
        >
          {relationships.find((rel) => rel.relationshipType === row.relationshipType)?.label ??
            label(row.relationshipType)}
        </Badge>
      ),
    },
    {
      key: "source",
      header: "Source",
      type: "enum",
      sortable: true,
      filterable: true,
      width: "1.1fr",
      enumOptions: sources.map(({ source, label }) => ({ value: source, label })),
      render: (row) => {
        const source = sourceOf(row.source);
        return (
          <span
            title={source?.description}
            className={cn("text-xs", source?.isModelOutput ? "text-annotation" : "text-muted-foreground")}
          >
            {source?.label}
          </span>
        );
      },
    },
    {
      key: "mentionCount",
      header: "Mentions",
      type: "number",
      sortable: true,
      align: "right",
      width: "0.8fr",
      render: (row) => row.mentionCount.toLocaleString(),
    },
    {
      key: "fileCount",
      header: "Files",
      type: "number",
      sortable: true,
      align: "right",
      width: "0.7fr",
      render: (row) => row.fileCount.toLocaleString(),
    },
    {
      key: "dateObservedEnd",
      header: "Last seen",
      type: "date",
      sortable: true,
      width: "1fr",
      render: (row) => formatDate(row.dateObservedEnd),
    },
  ];
}

/** People on the selected organization, one row per person<->organization link; sorting/filtering/paging run server-side. */
export function OrganizationPeopleTable({
  rows,
  total,
  page,
  limit,
  sortBy,
  sortOrder,
  filters,
  isLoading,
  onPageChange,
  onLimitChange,
  onSortChange,
  onFilterChange,
  onSelectUnit,
  chart,
  onMovePeople,
}: {
  rows: OrganizationPerson[];
  total: number;
  page: number;
  limit: number;
  sortBy: string;
  sortOrder: DataTableSortOrder;
  filters: DataTableFilters;
  isLoading: boolean;
  onPageChange: (page: number) => void;
  onLimitChange: (limit: number) => void;
  onSortChange: (sortBy: string, sortOrder: DataTableSortOrder) => void;
  onFilterChange: (key: string, value: DataTableFilters[string]) => void;
  onSelectUnit: (id: string) => void;
  /** The organization chart: with `onMovePeople`, rows can be moved to another organization in it. */
  chart?: OrgIndex;
  onMovePeople?: (relationshipIds: string[], organizationId: string) => void;
}) {
  const router = useRouter();
  const { data: ontology } = useOntology();
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const onPage = new Set(rows.map((row) => row.relationshipId));
  const selection = [...checked].filter((id) => onPage.has(id));
  const move =
    chart && onMovePeople
      ? {
          chart,
          checked: new Set(selection),
          onCheck: (id: string) =>
            setChecked((prev) => {
              const next = new Set(prev);
              if (next.has(id)) next.delete(id);
              else next.add(id);
              return next;
            }),
          onMove: (relationshipIds: string[], organizationId: string) => {
            onMovePeople(relationshipIds, organizationId);
            setChecked(new Set());
          },
        }
      : null;
  return (
    <div className="space-y-2">
      {move && selection.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-1.5">
          <span className="text-xs font-medium">
            {selection.length === 1 ? "1 person" : `${selection.length} people`} selected
          </span>
          <MoveMenu
            chart={move.chart}
            currentId={null}
            label="Move to…"
            onMove={(organizationId) => move.onMove(selection, organizationId)}
          />
          <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={() => setChecked(new Set())}>
            <X size={13} /> Clear
          </Button>
        </div>
      )}
      <DataTable
        columns={columns(
          onSelectUnit,
          personOrganizationRelationships(ontology),
          ontology?.relationshipSources ?? [],
          move
        )}
        data={rows}
        getRowId={(row) => row.relationshipId}
        total={total}
        page={page}
        limit={limit}
        sortBy={sortBy}
        sortOrder={sortOrder}
        defaultSortBy="displayName"
        defaultSortOrder="asc"
        filters={filters}
        isLoading={isLoading}
        onPageChange={onPageChange}
        onLimitChange={onLimitChange}
        onSortChange={onSortChange}
        onFilterChange={onFilterChange}
        onRowClick={(row) => router.push(`/entities/${row.person.id}`)}
        emptyMessage="No people on this organization with these filters."
      />
    </div>
  );
}
