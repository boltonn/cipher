"use client";

import { Pagination } from "@/components/pagination";
import { Button } from "@/components/ui/button";
import { useClientPage } from "@/hooks/use-client-page";
import { InfoHint } from "@/features/graph/components/graph-controls";
import { useEntityNames, useUpdateEntity } from "@/features/entities/hooks/use-entities";
import { useUnresolveName } from "@/features/entities/hooks/use-entity-matches";
import type { Entity } from "@/features/entities/types";
import { Check, Plus, Sparkles, Undo2 } from "lucide-react";
import { mentionSearchHref, soleDatasetId } from "@/features/search/links";
import Link from "next/link";
import { entityLabel } from "@/features/entities/lib/entity-label";

/**
 * The names the evidence uses for an entity -- every resolved name group -- next to its
 * curated aliases. Resolving a name points its mentions here but doesn't make it an alias:
 * a typo ("Greg BI"), a bare surname, or "friend" can resolve to Greg without being his
 * name. Add only the real alternate names as aliases. Each name links to its hits in search;
 * "Unmerge name group" takes a wrong one off the entity (`POST /entities/{id}/names/unresolve`).
 */
export function EntityNamesPanel({ entity }: { entity: Entity }) {
  const { data: names } = useEntityNames(entity.id);
  const update = useUpdateEntity(entity.id);
  const unresolve = useUnresolveName(entity.id);
  const aliases = entity.aliases ?? [];
  const { page, setPage, pageSize, total, pageItems } = useClientPage(names ?? []);

  if (!names?.length) {
    return <p className="text-xs italic text-muted-foreground">No names resolved to this entity yet.</p>;
  }

  return (
    <div className="space-y-2">
      <p className="text-[11px] text-muted-foreground">
        How the evidence refers to {entityLabel(entity.displayName)}. Resolving a name points its mentions here; it
        doesn&apos;t make it an alias. Names with a <span className="text-annotation">rule</span> were merged
        automatically. Add real alternate names (a full name, a nickname) — not typos, a bare surname, or greetings.
        Click a name to review its hits; <b>Unmerge name group</b> takes a wrong one off.{" "}
        <InfoHint
          className="inline-flex align-middle"
          text={
            <>
              <p>
                A <b>name group</b> is every mention of one spelling, such as all the &ldquo;Greg W&rdquo; mentions.
              </p>
              <p>
                <b>Unmerge name group</b> takes those mentions off {entityLabel(entity.displayName)} and sends the name
                back to the Resolve queue. Nothing is deleted.
              </p>
              <p>
                If it was merged automatically (the rule shows beside it), it is never merged into{" "}
                {entityLabel(entity.displayName)} again: the next resolution run gives it its own entity or suggests
                another one. If you resolved it yourself, its suggestions reopen. Aliases stay as they are.
              </p>
            </>
          }
        />
      </p>
      <ul className="divide-y divide-border/60 rounded-lg border border-border">
        {pageItems.map((name) => (
          <li
            key={name.normalizedValue}
            className="grid grid-cols-[minmax(0,1fr)_minmax(0,14rem)_6rem_auto_6.5rem] items-center gap-3 px-3 py-1.5 text-xs"
          >
            <Link
              href={mentionSearchHref(name.normalizedValue, soleDatasetId(entity.datasetIds))}
              className="min-w-0 truncate font-medium text-foreground hover:text-primary hover:underline"
              title={`Review "${name.surface}" in the evidence`}
            >
              {name.surface}
            </Link>
            {name.mergeRule ? (
              <span
                className="inline-flex min-w-0 max-w-full items-center justify-self-start gap-1 truncate rounded-md border border-annotation/40 bg-annotation/10 px-1.5 py-0.5 text-[11px] text-annotation"
                title={
                  name.mergedWith
                    ? `Merged automatically together with "${name.mergedWith}", which matched by: ${name.mergeRule}`
                    : `Merged automatically: ${name.mergeRule}`
                }
              >
                <Sparkles size={11} className="shrink-0" />
                <span className="truncate">
                  {name.mergedWith ? `came with ${name.mergedWith} · ${name.mergeRule}` : name.mergeRule}
                </span>
              </span>
            ) : (
              <span />
            )}
            <Link
              href={mentionSearchHref(name.normalizedValue, soleDatasetId(entity.datasetIds))}
              className="text-right text-[11px] tabular-nums text-muted-foreground hover:text-primary hover:underline"
              title={`Open the files with "${name.surface}" (body text and email headers) in Search › Text`}
            >
              {name.mentionCount.toLocaleString()} mention{name.mentionCount === 1 ? "" : "s"}
            </Link>
            <Button
              size="sm"
              variant="ghost"
              disabled={unresolve.isPending}
              className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
              onClick={() => unresolve.mutate(name.normalizedValue)}
              title={`Take every "${name.surface}" mention off ${entity.displayName}`}
            >
              <Undo2 size={11} /> Unmerge name group
            </Button>
            {name.isAlias ? (
              <span className="inline-flex items-center justify-end gap-1 px-2 text-[11px] text-muted-foreground">
                <Check size={11} /> Alias
              </span>
            ) : (
              <Button
                size="sm"
                variant="ghost"
                disabled={update.isPending}
                className="h-6 justify-self-end gap-1 px-2 text-[11px]"
                onClick={() => update.mutate({ aliases: [...aliases, name.surface] })}
              >
                <Plus size={11} /> Add as alias
              </Button>
            )}
          </li>
        ))}
      </ul>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={total}
        itemsPerPage={pageSize}
        onPageChange={setPage}
        className="mt-2 pb-0"
      />
    </div>
  );
}
