"use client";

import { Checkbox } from "@/components/ui/checkbox";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SortHead, type EntitySortOrder } from "@/features/entities/components/entities-table";
import type { EntityListItem, EntitySortKey } from "@/features/entities/types";
import type { GridSelection } from "@/hooks/use-grid-selection";
import { cn } from "@/lib/utils";
import { formatDistanceToNow } from "date-fns";
import { BadgeCheck, Building2, Network } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { EmblemAvatar } from "@/features/emblems/components/entity-avatar";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";

interface OrganizationsTableProps {
  organizations: EntityListItem[];
  sortBy: EntitySortKey;
  sortOrder: EntitySortOrder;
  onSortChange: (key: EntitySortKey) => void;
  selection: GridSelection;
}

/** The organizations list as rows: sub-organizations, evidence and relationships per organization. */
export function OrganizationsTable({
  organizations,
  sortBy,
  sortOrder,
  onSortChange,
  selection,
}: OrganizationsTableProps) {
  const router = useRouter();
  const ids = organizations.map((org) => org.id);
  const { data: avatars } = useEmblemAvatars(ids);
  const selectedCount = ids.filter((id) => selection.selectedIds.has(id)).length;
  const sortProps = { sortBy, sortOrder, onSortChange };
  const count = (n: number) => (
    <span className={cn("text-xs tabular-nums", n ? "text-foreground" : "text-muted-foreground/60")}>
      {n.toLocaleString()}
    </span>
  );

  return (
    <div className="overflow-hidden rounded-xl border border-border">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead className="w-8">
              <Checkbox
                aria-label="Select every organization on this page"
                checked={selectedCount === 0 ? false : selectedCount === ids.length ? true : "indeterminate"}
                onCheckedChange={(checked) => (checked ? selection.selectAll(ids) : selection.clear())}
              />
            </TableHead>
            <SortHead label="Name" sortKey="displayName" {...sortProps} />
            <TableHead className="text-right">Sub-organizations</TableHead>
            <SortHead label="Mentions" sortKey="mentionCount" className="[&>button]:ml-auto" {...sortProps} />
            <TableHead className="text-right">Files</TableHead>
            <TableHead className="text-right">Relationships</TableHead>
            <SortHead label="Updated" sortKey="dateUpdated" {...sortProps} />
          </TableRow>
        </TableHeader>
        <TableBody>
          {organizations.map((org) => {
            const isSelected = selection.selectedIds.has(org.id);
            return (
              <TableRow
                key={org.id}
                className={cn("group cursor-pointer", isSelected && "bg-primary/5")}
                data-state={isSelected ? "selected" : undefined}
                onClick={(event) => {
                  if (selection.selectedIds.size > 0 || event.shiftKey) selection.toggle(org.id, ids, event.shiftKey);
                  else router.push(`/organizations/${org.id}`);
                }}
              >
                <TableCell onClick={(event) => event.stopPropagation()}>
                  <Checkbox
                    aria-label={isSelected ? `Deselect ${org.displayName}` : `Select ${org.displayName}`}
                    checked={isSelected}
                    onClick={(event) => {
                      event.preventDefault();
                      selection.toggle(org.id, ids, event.shiftKey);
                    }}
                  />
                </TableCell>
                <TableCell className="max-w-96">
                  <Link
                    href={`/organizations/${org.id}`}
                    onClick={(event) => event.stopPropagation()}
                    className="flex items-center gap-2 font-medium text-foreground group-hover:text-primary"
                  >
                    {/* a wide slot so wordmark logos stay legible and names line up */}
                    <span className="flex h-5 w-8 shrink-0 items-center justify-center">
                      <EmblemAvatar
                        emblemId={avatars?.[org.id]}
                        fallback={<Building2 size={13} className="text-muted-foreground" />}
                        className="h-5 w-8"
                      />
                    </span>
                    <span className="truncate">{entityLabel(org.displayName)}</span>
                    {org.isVerified && <BadgeCheck size={13} className="shrink-0 text-primary" />}
                  </Link>
                </TableCell>
                <TableCell className="text-right">{count(org.subUnitCount)}</TableCell>
                <TableCell className="text-right">{count(org.mentionCount)}</TableCell>
                <TableCell className="text-right">{count(org.fileCount)}</TableCell>
                <TableCell className="text-right">
                  <span className="inline-flex items-center gap-1">
                    <Network size={11} className="text-muted-foreground" />
                    {count(org.relationshipCount)}
                  </span>
                </TableCell>
                <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                  {formatDistanceToNow(new Date(org.dateUpdated), { addSuffix: true })}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
