"use client";

import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntityRelatedInfinite } from "@/features/entities/hooks/use-entities";
import { cn, humanize } from "@/lib/utils";
import { Loader2 } from "lucide-react";
import Link from "next/link";

const EVIDENCE_LABELS: Record<string, string> = {
  postedToList: "Posted to the list",
  posted_to_list: "Posted to the list",
  saved_community: "Saved from a community",
  analyst_set: "Picked on the graph",
};

/** A group's members (`member_of` edges into it) as a table: who, how often they posted, how we know. */
export function GroupMembers({ entityId }: { entityId: string }) {
  const { data, isPending, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useEntityRelatedInfinite(entityId, {
      sort: "name",
      direction: "in",
      relationshipType: "memberOf",
    });
  const rows = data?.pages.flatMap((p) => p.data) ?? [];
  const total = data?.pages[0]?.total ?? 0;

  if (isPending) {
    return <Loader2 size={16} className="animate-spin text-muted-foreground" />;
  }
  if (total === 0) {
    return (
      <p className="text-xs text-muted-foreground">
        No members known yet. A person is added when an email they sent to the
        list resolves to them, so run extract-relationships again after
        resolving entities.
      </p>
    );
  }

  return (
    <div className="space-y-2">
      <div className="overflow-hidden rounded-lg border border-border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Member</TableHead>
              <TableHead className="w-32 text-right">Posts</TableHead>
              <TableHead className="w-48">How we know</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => {
              const meta = ENTITY_TYPE_META[r.entity.entityType];
              const posts = r.attributes?.posts;
              const evidence = r.attributes?.evidence;
              return (
                <TableRow key={r.entity.id}>
                  <TableCell>
                    <Link
                      href={`/entities/${r.entity.id}`}
                      className="flex items-center gap-2 text-xs font-medium text-foreground hover:text-primary"
                    >
                      <meta.Icon
                        size={13}
                        className={cn("shrink-0", meta.textClass)}
                      />
                      {r.entity.displayName}
                    </Link>
                  </TableCell>
                  <TableCell className="text-right text-xs tabular-nums">
                    {typeof posts === "number" ? posts.toLocaleString() : "—"}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {typeof evidence === "string"
                      ? (EVIDENCE_LABELS[evidence] ?? humanize(evidence))
                      : "Added by hand"}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        {rows.length} of {total}
        {hasNextPage && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => fetchNextPage()}
            disabled={isFetchingNextPage}
            className="h-7 text-xs text-primary"
          >
            {isFetchingNextPage && (
              <Loader2 size={12} className="mr-1.5 animate-spin" />
            )}
            Load more
          </Button>
        )}
      </div>
    </div>
  );
}
