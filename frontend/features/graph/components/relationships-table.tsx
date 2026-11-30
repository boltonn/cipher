"use client";

import { Pagination } from "@/components/pagination";
import { SearchInput } from "@/components/search-input";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { entitiesService } from "@/features/entities/api";
import type {
  EntitySummary,
  RelationshipType,
} from "@/features/entities/types";
import { graphService } from "@/features/graph/api";
import { InfoHint } from "@/features/graph/components/graph-controls";
import { RelationshipBullets } from "@/features/graph/components/relationship-bullets";
import {
  CreateRelationshipDialog,
  type RelationshipEnds,
} from "@/features/graph/components/create-relationship-dialog";
import { RELATIONSHIP_LAYERS } from "@/features/graph/lib/relationship-layers";
import type {
  RelationshipRow,
  RelationshipTableSort,
} from "@/features/graph/types";
import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { cn, humanize } from "@/lib/utils";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { format } from "date-fns";
import {
  ArrowRight,
  Combine,
  Loader2,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

const PAGE_SIZES = [25, 50, 100, 200];
const TYPES = RELATIONSHIP_LAYERS.flatMap((layer) => layer.types);
const ALL = "all";

const SORTS: { value: RelationshipTableSort; label: string }[] = [
  { value: "weight", label: "Most frequent" },
  { value: "recent", label: "Most recent" },
  { value: "type", label: "By relationship" },
];

const errorText = (error: unknown) =>
  isAxiosError(error)
    ? String(error.response?.data?.detail ?? error.message)
    : String(error);

interface RelationshipsTableProps {
  datasetId: string;
  /** only relationships touching these (a community); empty = the whole dataset */
  entityIds: string[];
  /** what `entityIds` is, for the empty state, e.g. "this community" */
  scopeLabel: string;
  /** the inspected node: "Add relationship" starts from it */
  selected: { id: string; name: string } | null;
  onSelect: (id: string) => void;
}

/** Stored relationships as rows you can fix: change type, delete, merge the two ends, add one. */
export function RelationshipsTable({
  datasetId,
  entityIds,
  scopeLabel,
  selected,
  onSelect,
}: RelationshipsTableProps) {
  const [query, setQuery] = useState("");
  const [type, setType] = useState<RelationshipType | typeof ALL>(ALL);
  const [sort, setSort] = useState<RelationshipTableSort>("weight");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [deleting, setDeleting] = useState<RelationshipRow | null>(null);
  const [merging, setMerging] = useState<RelationshipRow | null>(null);
  const [adding, setAdding] = useState<RelationshipEnds | null>(null);

  const search = {
    datasetId,
    entityIds,
    relationshipTypes: type === ALL ? [] : [type],
    query: query || undefined,
    sort,
    page,
    limit: pageSize,
  };
  const { data, isPending, isFetching } = useQuery({
    queryKey: ["graph", "relationships", search],
    queryFn: () => graphService.searchRelationships(search),
    placeholderData: keepPreviousData,
  });
  const fail = (error: unknown) => toast.error(errorText(error));
  const changeType = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ id, to }: { id: string; to: RelationshipType }) =>
      graphService.updateRelationship(id, { relationshipType: to }),
    onSuccess: () => toast.success("Relationship changed"),
    onError: fail,
  });
  const remove = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: (id: string) => graphService.deleteRelationship(id),
    onSuccess: () => toast.success("Relationship deleted"),
    onError: fail,
  });
  const merge = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: ({ keep, fold }: { keep: string; fold: string }) =>
      entitiesService.merge(keep, [fold]),
    onSuccess: () => toast.success("Merged"),
    onError: fail,
  });
  const reset = () => setPage(1);
  const rows = data?.data ?? [];

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput
          value={query}
          onSearch={(q) => {
            setQuery(q);
            reset();
          }}
          placeholder="Either end's name…"
          ariaLabel="Search relationships"
          historyKey={false}
          className="h-8 w-56"
        />
        <Select
          value={type}
          onValueChange={(v) => {
            setType(v as RelationshipType | typeof ALL);
            reset();
          }}
        >
          <SelectTrigger className="h-8 w-44 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL} className="text-xs">
              All relationships
            </SelectItem>
            {TYPES.map((t) => (
              <SelectItem key={t} value={t} className="text-xs">
                {humanize(t)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={sort}
          onValueChange={(v) => {
            setSort(v as RelationshipTableSort);
            reset();
          }}
        >
          <SelectTrigger className="h-8 w-40 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {SORTS.map((s) => (
              <SelectItem key={s.value} value={s.value} className="text-xs">
                {s.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {isFetching && (
          <Loader2 size={13} className="animate-spin text-muted-foreground" />
        )}
        <Button
          size="sm"
          variant="outline"
          className="ml-auto h-8 gap-1.5 text-xs"
          onClick={() => setAdding({ srcId: selected?.id })}
        >
          <Plus size={13} />
          {selected
            ? `Add relationship from ${selected.name}`
            : "Add relationship"}
        </Button>
      </div>

      <div className="min-h-0 overflow-auto rounded-xl border border-border">
        <Table>
          <TableHeader className="sticky top-0 z-10 bg-card">
            <TableRow>
              <TableHead>From</TableHead>
              <TableHead>
                <span className="inline-flex items-center gap-1">
                  Relationship
                  <InfoHint
                    text={
                      <RelationshipBullets
                        ontologyLink
                        types={TYPES}
                        intro="What each kind of relationship means:"
                      />
                    }
                  />
                </span>
              </TableHead>
              <TableHead>To</TableHead>
              <TableHead
                className="text-right"
                title="How many times: emails sent that way, calls…"
              >
                Weight
              </TableHead>
              <TableHead>First</TableHead>
              <TableHead>Last</TableHead>
              <TableHead>Source</TableHead>
              <TableHead className="w-10" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {isPending ? (
              <TableRow>
                <TableCell
                  colSpan={8}
                  className="py-8 text-center text-xs text-muted-foreground"
                >
                  <Loader2 size={14} className="mx-auto animate-spin" />
                </TableCell>
              </TableRow>
            ) : rows.length === 0 ? (
              <TableRow>
                <TableCell
                  colSpan={8}
                  className="py-8 text-center text-xs text-muted-foreground"
                >
                  No relationships in {scopeLabel} match.
                </TableCell>
              </TableRow>
            ) : (
              rows.map((row) => (
                <TableRow key={row.id} className="text-xs">
                  <TableCell className="max-w-56">
                    <End entity={row.src} onSelect={onSelect} />
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    <span className="inline-flex items-center gap-1">
                      {humanize(row.relationshipType)}
                      <ArrowRight size={11} />
                    </span>
                  </TableCell>
                  <TableCell className="max-w-56">
                    <End entity={row.dst} onSelect={onSelect} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {row.weight?.toLocaleString() ?? "—"}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {row.dateObservedStart
                      ? format(new Date(row.dateObservedStart), "MMM d, yyyy")
                      : "—"}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {row.dateObservedEnd
                      ? format(new Date(row.dateObservedEnd), "MMM d, yyyy")
                      : "—"}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {humanize(row.source)}
                  </TableCell>
                  <TableCell>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label="Relationship actions"
                          className="size-7 p-0"
                        >
                          <MoreHorizontal size={14} />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-56">
                        <DropdownMenuSub>
                          <DropdownMenuSubTrigger className="text-xs">
                            <Pencil size={13} /> Change relationship
                          </DropdownMenuSubTrigger>
                          <DropdownMenuSubContent className="max-h-72 overflow-y-auto">
                            {TYPES.filter(
                              (t) => t !== row.relationshipType
                            ).map((t) => (
                              <DropdownMenuItem
                                key={t}
                                className="text-xs"
                                onSelect={() =>
                                  changeType.mutate({ id: row.id, to: t })
                                }
                              >
                                {humanize(t)}
                              </DropdownMenuItem>
                            ))}
                          </DropdownMenuSubContent>
                        </DropdownMenuSub>
                        <DropdownMenuItem
                          className="text-xs"
                          onSelect={() =>
                            setAdding({ srcId: row.src.id, dstId: row.dst.id })
                          }
                        >
                          <Plus size={13} /> Add another relationship between
                          these two
                        </DropdownMenuItem>
                        {row.src.entityType === row.dst.entityType && (
                          <DropdownMenuItem
                            className="text-xs"
                            onSelect={() => setMerging(row)}
                          >
                            <Combine size={13} /> Merge the two (same{" "}
                            {ENTITY_TYPE_META[
                              row.src.entityType
                            ].label.toLowerCase()}
                            )
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          className="text-xs text-destructive"
                          onSelect={() => setDeleting(row)}
                        >
                          <Trash2 size={13} /> Delete relationship
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={data?.total ?? 0}
        itemsPerPage={pageSize}
        onPageChange={setPage}
        pageSize={pageSize}
        pageSizeOptions={PAGE_SIZES}
        onPageSizeChange={(size) => {
          setPageSize(size);
          reset();
        }}
        className="shrink-0"
      />

      <AlertDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this relationship?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleting &&
                `${deleting.src.displayName} ${humanize(deleting.relationshipType).toLowerCase()} ${deleting.dst.displayName}. `}
              The entities stay. If it came from extraction and the evidence is
              still in the data, a later extraction run can add it again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => deleting && remove.mutate(deleting.id)}
              className="bg-destructive text-white hover:bg-destructive/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={!!merging}
        onOpenChange={(open) => !open && setMerging(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Merge these two?</AlertDialogTitle>
            <AlertDialogDescription>
              {merging &&
                `${merging.dst.displayName} will be folded into ${merging.src.displayName}: its mentions, relationships and reviews move over and its name becomes an alias. `}
              Only an auto-created entity can be folded in; a verified one is
              never removed this way.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() =>
                merging &&
                merge.mutate({ keep: merging.src.id, fold: merging.dst.id })
              }
            >
              Merge
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <CreateRelationshipDialog
        ends={adding}
        datasetIds={[datasetId]}
        onClose={() => setAdding(null)}
      />
    </div>
  );
}

function End({
  entity,
  onSelect,
}: {
  entity: EntitySummary;
  onSelect: (id: string) => void;
}) {
  const meta = ENTITY_TYPE_META[entity.entityType];
  return (
    <button
      type="button"
      onClick={() => onSelect(entity.id)}
      className="flex max-w-full items-center gap-1.5 text-left font-medium text-foreground hover:text-primary"
    >
      <meta.Icon size={13} className={cn("shrink-0", meta.textClass)} />
      <span className="truncate">{entity.displayName}</span>
    </button>
  );
}
