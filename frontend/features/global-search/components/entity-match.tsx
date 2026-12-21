"use client";

import { Button } from "@/components/ui/button";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { type EntityListItem, SELECTOR_TYPE_LABELS } from "@/features/entities/types";
import { canHaveEmblem, EmblemAvatar } from "@/features/emblems/components/entity-avatar";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";
import { cn } from "@/lib/utils";
import { Filter, Share2 } from "lucide-react";
import Link from "next/link";

interface EntityMatchProps {
  entity: EntityListItem;
  /** Narrow the search to files mentioning it. */
  onFilter: () => void;
}

function describe(entity: EntityListItem) {
  const kind = entity.selectorType
    ? SELECTOR_TYPE_LABELS[entity.selectorType]
    : ENTITY_TYPE_META[entity.entityType].label;
  const files = entity.fileCount
    ? `${entity.fileCount.toLocaleString()} ${entity.fileCount === 1 ? "file" : "files"}`
    : null;
  return [kind, files, entity.isProvisional && "unverified"].filter(Boolean).join(" · ");
}

function EntityIcon({ entity, isLarge }: { entity: EntityListItem; isLarge?: boolean }) {
  const entityMeta = ENTITY_TYPE_META[entity.entityType];
  const meta = entity.selectorType ? SELECTOR_TYPE_META[entity.selectorType] : entityMeta;
  const { data: avatars } = useEmblemAvatars(canHaveEmblem(entity.entityType) ? [entity.id] : []);
  const emblemId = avatars?.[entity.id];
  if (emblemId)
    return (
      <EmblemAvatar
        emblemId={emblemId}
        fallback={null}
        className={cn("rounded-lg border border-border/60 p-0.5", isLarge ? "size-12" : "size-8")}
      />
    );
  return (
    <span
      className={cn(
        "grid shrink-0 place-items-center rounded-full",
        isLarge ? "size-12" : "size-8",
        entityMeta.bgClass
      )}
    >
      <meta.Icon className={cn(isLarge ? "size-6" : "size-4", entityMeta.textClass)} />
    </span>
  );
}

/** The best name match, featured above the results. */
export function TopMatch({ entity, onFilter }: EntityMatchProps) {
  return (
    <section
      aria-label="Top match"
      className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border border-border bg-muted/30 p-4"
    >
      <EntityIcon entity={entity} isLarge />
      <div className="min-w-0 flex-1">
        <Link
          href={`/entities/${entity.id}`}
          className="block truncate text-xl font-semibold text-foreground hover:underline"
        >
          {entityLabel(entity.displayName)}
        </Link>
        <p className="text-sm text-muted-foreground">{describe(entity)}</p>
      </div>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" className="h-8 gap-1.5 text-xs" onClick={onFilter}>
          <Filter className="size-3.5" /> Files mentioning
        </Button>
        <Button asChild variant="outline" size="sm" className="h-8 gap-1.5 text-xs">
          <Link href={`/graph?seed=${entity.id}`}>
            <Share2 className="size-3.5" /> Graph
          </Link>
        </Button>
      </div>
    </section>
  );
}

/** Any other name match: one compact row. */
export function EntityRow({ entity, onFilter }: EntityMatchProps) {
  const name = entityLabel(entity.displayName);
  return (
    <div className="flex items-center gap-3 rounded-lg px-2 py-1.5 transition-colors hover:bg-muted">
      <EntityIcon entity={entity} />
      <Link href={`/entities/${entity.id}`} className="group min-w-0 flex-1" title={name}>
        <span className="block truncate text-sm text-foreground group-hover:underline">{name}</span>
        <span className="block truncate text-xs text-muted-foreground">{describe(entity)}</span>
      </Link>
      <div className="flex shrink-0 text-muted-foreground">
        <Button
          variant="ghost"
          size="icon"
          className="size-7"
          title="Files mentioning it"
          aria-label={`Files mentioning ${name}`}
          onClick={onFilter}
        >
          <Filter className="size-3.5" />
        </Button>
        <Button asChild variant="ghost" size="icon" className="size-7">
          <Link href={`/graph?seed=${entity.id}`} title="Open in the graph" aria-label={`Open ${name} in the graph`}>
            <Share2 className="size-3.5" />
          </Link>
        </Button>
      </div>
    </div>
  );
}
