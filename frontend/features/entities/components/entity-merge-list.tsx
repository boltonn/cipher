"use client";

import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { FeatureChip } from "@/features/entities/components/resolution-feature-chip";
import { InvalidateEntityDialog } from "@/features/entities/components/invalidate-entity-dialog";
import {
  useEntityMergeCandidates,
  usePossibleDuplicates,
  usePromoteEntity,
  useResolveMatch,
} from "@/features/entities/hooks/use-entity-matches";
import type { Entity, EntityMatch, EntityType } from "@/features/entities/types";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { cn } from "@/lib/utils";
import { ArrowRight, Ban, BadgeCheck, Check, GitMerge, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

/**
 * "Possible duplicates" panel for a single entity's dossier page: on an auto-created entity, the
 * existing ones it may be; on an established one, the auto-created ones that may be it. Renders
 * nothing when resolution filed no merge proposals either way.
 */
export function EntityMergePanel({ entity }: { entity: Entity }) {
  const { data: candidates, isPending } = useEntityMergeCandidates(entity.id);
  const duplicates = usePossibleDuplicates(entity.id);
  const resolve = useResolveMatch();
  const pending = (candidates ?? []).filter((c) => c.status === "pending");

  const possibleDuplicates = <PossibleDuplicates entity={entity} duplicates={duplicates.data ?? []} />;
  if (!entity.isProvisional) return possibleDuplicates;
  if (isPending) return null;

  return (
    <TooltipProvider delayDuration={150}>
      <div className="rounded-lg border border-annotation/30 bg-annotation/[0.04] p-3">
        <p className="flex items-center gap-2 text-xs font-medium">
          <GitMerge size={13} className="text-annotation" />
          {pending.length > 0 ? "This looks like an existing entity" : "Auto-created entity"}
        </p>
        <p className="mt-1 text-[11px] text-muted-foreground">
          The resolver created this entity because no canonical match was found at the time.{" "}
          {pending.length > 0
            ? "Merge it into the existing one (its name becomes an alias), or verify it if it's someone new."
            : "Verify it if it's a real, distinct entity."}
        </p>
        <StubActions entity={entity} className="mt-2" />
        <ul className="mt-2 space-y-1.5 empty:hidden">
          {pending.map((c) => (
            <MergeCandidateRow
              key={c.id}
              match={c}
              disabled={resolve.isPending}
              onMerge={() =>
                resolve.mutate({
                  matchId: c.id,
                  status: "confirmed",
                })
              }
              onKeep={() =>
                resolve.mutate({
                  matchId: c.id,
                  status: "rejected",
                })
              }
            />
          ))}
        </ul>
      </div>
      {possibleDuplicates}
    </TooltipProvider>
  );
}

/** Auto-created entities that may be this established one: merge each in, or keep it separate. */
function PossibleDuplicates({ entity, duplicates }: { entity: Entity; duplicates: EntityMatch[] }) {
  const resolve = useResolveMatch();
  if (duplicates.length === 0) return null;
  return (
    <div className="rounded-lg border border-annotation/30 bg-annotation/[0.04] p-3">
      <p className="flex items-center gap-2 text-xs font-medium">
        <GitMerge size={13} className="text-annotation" />
        {duplicates.length === 1 ? "1 possible duplicate" : `${duplicates.length} possible duplicates`}
        <span className="font-normal text-muted-foreground">
          — other names and auto-created entities that may be {entityLabel(entity.displayName)}
        </span>
      </p>
      <ul className="mt-2 divide-y divide-border/60">
        {duplicates.map((match) => (
          <li key={match.id} className="flex items-center gap-2 py-1.5 text-xs">
            {match.provisionalEntityId ? (
              <Link
                href={`/entities/${match.provisionalEntityId}`}
                className="truncate font-medium hover:underline"
                title="Open it"
              >
                {entityLabel(match.provisionalName)}
              </Link>
            ) : (
              <span className="truncate font-medium" title="A name not resolved to any entity yet">
                “{match.normalizedValue}”
                {match.mentionCount != null && (
                  <span className="ml-1.5 font-normal text-muted-foreground">
                    {match.mentionCount.toLocaleString()} mention{match.mentionCount === 1 ? "" : "s"}
                  </span>
                )}
              </span>
            )}
            <span className="shrink-0 text-[11px] tabular-nums text-annotation">
              {Math.round(match.similarityScore * 100)}%
            </span>
            <span className="ml-auto flex shrink-0 gap-1">
              <Button
                size="sm"
                disabled={resolve.isPending}
                onClick={() => resolve.mutate({ matchId: match.id, status: "confirmed" })}
                className="h-6 gap-1 px-2 text-[11px]"
              >
                {match.provisionalEntityId ? (
                  <>
                    <GitMerge size={11} /> Merge in
                  </>
                ) : (
                  <>
                    <Check size={11} /> Accept
                  </>
                )}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={resolve.isPending}
                onClick={() => resolve.mutate({ matchId: match.id, status: "rejected" })}
                className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-foreground"
              >
                <X size={11} /> {match.provisionalEntityId ? "Keep separate" : "Reject"}
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Stub-level decisions: a new canonical entity, or not an entity at all. */
function StubActions({
  entity,
  className,
}: {
  entity: Pick<Entity, "id" | "displayName" | "entityType">;
  className?: string;
}) {
  const promote = usePromoteEntity();
  const [invalidating, setInvalidating] = useState(false);
  const noun = entity.entityType === "person" ? "person" : "entity";

  return (
    <span className={cn("inline-flex items-center gap-1", className)}>
      <Button
        size="sm"
        variant="outline"
        disabled={promote.isPending}
        onClick={() => promote.mutate(entity.id)}
        className="h-6 gap-1 px-2 text-[11px]"
        title={`None of these — keep it as a new ${noun}`}
      >
        <BadgeCheck size={11} /> Verify as new {noun}
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => setInvalidating(true)}
        className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
      >
        <Ban size={11} /> Not an entity
      </Button>
      <InvalidateEntityDialog entity={entity} open={invalidating} onOpenChange={setInvalidating} />
    </span>
  );
}

function MergeCandidateRow({
  match,
  disabled,
  onMerge,
  onKeep,
}: {
  match: EntityMatch;
  disabled?: boolean;
  onMerge: () => void;
  onKeep: () => void;
}) {
  const meta = match.entityType ? ENTITY_TYPE_META[match.entityType as EntityType] : undefined;
  const Icon = meta?.Icon;
  const href =
    match.entityType === "person" && match.entityPersonId
      ? `/persons/${match.entityPersonId}`
      : `/entities/${match.entityId}`;
  const features = (match.explanation?.features ?? [])
    .filter((f) => f.level !== "none")
    .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));

  return (
    <li className="rounded-md border border-border/60 bg-muted/30 p-2">
      <div className="flex items-center gap-2 text-xs">
        <ArrowRight size={12} className="shrink-0 text-muted-foreground" />
        {Icon && <Icon size={13} className={cn("shrink-0", meta?.textClass)} />}
        <Link href={href} className="truncate font-medium hover:underline" title="Open this entity">
          {match.entityName ?? match.entityId.slice(0, 8)}
        </Link>
        <span className="shrink-0 text-[11px] uppercase tracking-wide text-muted-foreground/70">
          {meta?.label ?? "entity"}
        </span>
        {match.matchMethod === "assistant" ? (
          <span className="ml-auto shrink-0 rounded-full bg-annotation/15 px-1.5 text-[11px] text-annotation">
            suggested from chat
          </span>
        ) : (
          <span className="ml-auto shrink-0 text-[11px] tabular-nums text-muted-foreground">
            {match.similarityScore.toFixed(2)}
          </span>
        )}
      </div>

      {features.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {features.map((f) => (
            <FeatureChip key={f.name} feature={f} />
          ))}
        </div>
      )}

      <div className="mt-2 flex items-center gap-1.5">
        <Button size="sm" disabled={disabled} onClick={onMerge} className="h-6 gap-1 px-2 text-[11px]">
          <GitMerge size={11} /> Merge into this
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={disabled}
          onClick={onKeep}
          className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-foreground"
        >
          <X size={11} /> Keep separate
        </Button>
      </div>
    </li>
  );
}
