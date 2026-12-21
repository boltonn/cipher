"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { RelationshipEvidenceList } from "@/features/graph/components/relationship-evidence";
import {
  useEntityRelatedInfinite,
  useRelationshipSuggestions,
  useResolveRelationshipSuggestion,
} from "@/features/entities/hooks/use-entities";
import {
  FAMILY_ROLE_INVERSE,
  DERIVED_RELATIONSHIPS,
  PHONE_KINDS,
  type PhoneKind,
  RELATIONSHIP_TYPES,
  type RelatedEntitySort,
  type RelationshipSuggestion,
  type RelationshipType,
  type TraversalDirection,
} from "@/features/entities/types";
import { cn, humanize } from "@/lib/utils";
import { graphService } from "@/features/graph/api";
import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { useMutation } from "@tanstack/react-query";
import { Check, ChevronDown, Loader2, Pencil, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { RestrictedEvidenceNote } from "@/features/entities/components/restricted-evidence";

const SORTS: { value: RelatedEntitySort; label: string }[] = [
  { value: "weight", label: "Strength" },
  { value: "recent", label: "Recent" },
  { value: "name", label: "Name" },
];

const DIRECTIONS: { value: TraversalDirection; label: string }[] = [
  { value: "both", label: "Both" },
  { value: "out", label: "Out" },
  { value: "in", label: "In" },
];

/**
 * The dossier's Relationships section: every neighbour of an entity, sortable by
 * edge strength (message count) / recency / name, filterable by direction and
 * relationship type, paged with "load more".
 */
/**
 * An entity's relationships, sortable and filterable. `excludeSelectors` leaves out its selectors
 * (has_selector links) on pages that list them in a Selectors section of their own.
 */
export function EntityRelationships({
  entityId,
  excludeSelectors = false,
}: {
  entityId: string;
  excludeSelectors?: boolean;
}) {
  const [sort, setSort] = useState<RelatedEntitySort>("weight");
  const [direction, setDirection] = useState<TraversalDirection>("both");
  const [relType, setRelType] = useState<RelationshipType | "all">("all");

  const { data, isPending, hasNextPage, fetchNextPage, isFetchingNextPage } = useEntityRelatedInfinite(entityId, {
    sort,
    direction,
    relationshipType: relType === "all" ? undefined : relType,
    excludeEntityType: excludeSelectors ? "selector" : undefined,
  });

  const rows = data?.pages.flatMap((p) => p.data) ?? [];
  const total = data?.pages[0]?.total ?? 0;

  if (isPending) {
    return <Loader2 size={16} className="animate-spin text-muted-foreground" />;
  }
  if (total === 0) {
    return (
      <div className="space-y-3">
        <p className="text-[11px] italic text-muted-foreground">No relationships recorded yet.</p>
        <RestrictedEvidenceNote entityId={entityId} kind="relationship" />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Seg options={SORTS} value={sort} onChange={setSort} />
        <Seg options={DIRECTIONS} value={direction} onChange={setDirection} />
        <Select value={relType} onValueChange={(v) => setRelType(v as RelationshipType | "all")}>
          <SelectTrigger className="h-7 w-36 bg-muted/40 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">
              All types
            </SelectItem>
            {RELATIONSHIP_TYPES.filter((t) => !DERIVED_RELATIONSHIPS.includes(t)).map((t) => (
              <SelectItem key={t} value={t} className="text-xs">
                {humanize(t)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="ml-auto text-[11px] text-muted-foreground">
          {rows.length} of {total}
        </span>
      </div>

      <ul className="divide-y divide-border/60 overflow-hidden rounded-lg border border-border">
        {rows.map((r, i) => (
          <RelatedRow key={`${r.entity.id}-${r.relationshipType}-${i}`} row={r} entityId={entityId} />
        ))}
      </ul>

      {hasNextPage && (
        <div className="flex justify-center">
          <Button
            variant="ghost"
            onClick={() => fetchNextPage()}
            disabled={isFetchingNextPage}
            className="text-xs text-primary"
          >
            {isFetchingNextPage && <Loader2 size={12} className="mr-2 animate-spin" />}
            Load more
          </Button>
        </div>
      )}
      <RestrictedEvidenceNote entityId={entityId} kind="relationship" />
    </div>
  );
}

type RelatedRowData = NonNullable<ReturnType<typeof useEntityRelatedInfinite>["data"]>["pages"][number]["data"][number];

/** One neighbour; the chevron opens the evidence behind the relationship. */
function RelatedRow({ row: r, entityId }: { row: RelatedRowData; entityId: string }) {
  const [open, setOpen] = useState(false);
  const meta = ENTITY_TYPE_META[r.entity.entityType];
  const Glyph = (r.selectorType && SELECTOR_TYPE_META[r.selectorType]?.Icon) || meta.Icon;
  const selectorLabel = r.selectorType ? SELECTOR_TYPE_META[r.selectorType]?.label : null;
  const rawRole = typeof r.attributes?.role === "string" ? r.attributes.role : null;
  const role = rawRole ? (r.direction === "in" ? (FAMILY_ROLE_INVERSE[rawRole] ?? rawRole) : rawRole) : null;
  const hasEvidence = !DERIVED_RELATIONSHIPS.includes(r.relationshipType);
  const isPhone = r.direction === "out" && r.relationshipType === "hasSelector" && r.selectorType === "phone";
  const isHome = r.relationshipType === "livesAt";
  const phoneKind = isPhone && typeof r.attributes?.phoneKind === "string" ? r.attributes.phoneKind : null;
  const lived = isHome ? livedSpan(r.dateObservedStart, r.dateObservedEnd) : null;
  return (
    <li>
      <div className="flex items-center transition-colors hover:bg-muted/30">
        <Link href={`/entities/${r.entity.id}`} className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2 text-xs">
          <Glyph size={13} className={cn("shrink-0", meta.textClass)} aria-label={selectorLabel ?? undefined} />
          <span className="min-w-0 flex-1 truncate font-medium text-foreground">
            {entityLabel(r.entity.displayName)}
            {selectorLabel && <span className="ml-2 font-normal text-muted-foreground">{selectorLabel}</span>}
          </span>
          <span className="shrink-0 text-[11px] uppercase tracking-wide text-muted-foreground">
            {r.direction === "in" ? "← " : ""}
            {r.relationshipType === "familyOf" && role
              ? role
              : `${humanize(r.relationshipType)}${role ? ` · ${role}` : ""}`}
          </span>
          {typeof r.weight === "number" && (
            <span
              className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-muted-foreground"
              title="messages exchanged"
            >
              {r.weight.toLocaleString()}
            </span>
          )}
          {phoneKind && (
            <span className="shrink-0 rounded border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground">
              {phoneKind}
            </span>
          )}
          {lived && <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">{lived}</span>}
          {typeof r.mentionCount === "number" && r.entity.entityType === "selector" && (
            <span className="shrink-0 text-[11px] text-muted-foreground">
              {r.mentionCount.toLocaleString()} mentions
            </span>
          )}
        </Link>
        {(isPhone || isHome) && r.relationshipId && (
          <EdgeDetailsEditor
            relationshipId={r.relationshipId}
            kind={isPhone ? "phone" : "home"}
            phoneKind={phoneKind as PhoneKind | null}
            start={r.dateObservedStart ?? null}
            end={r.dateObservedEnd ?? null}
          />
        )}
        {hasEvidence && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-label={open ? "Hide evidence" : "Show evidence"}
            title="Evidence"
            className="shrink-0 px-2.5 py-2 text-muted-foreground hover:text-foreground"
          >
            <ChevronDown size={14} className={cn("transition-transform", open && "rotate-180")} />
          </button>
        )}
      </div>
      {open && (
        <RelationshipEvidenceList
          srcEntityId={r.direction === "in" ? r.entity.id : entityId}
          dstEntityId={r.direction === "in" ? entityId : r.entity.id}
          relationshipType={r.relationshipType}
          className="border-t border-border/60 bg-muted/10 px-3 py-2"
        />
      )}
    </li>
  );
}

/** `2018 – 2021`, `since 2018`, `until 2021`, or null when no date is known. */
function livedSpan(start?: string | null, end?: string | null): string | null {
  const year = (d?: string | null) => (d ? new Date(d).getFullYear() : null);
  const [from, to] = [year(start), year(end)];
  if (from && to) return from === to ? String(from) : `${from} – ${to}`;
  if (from) return `since ${from}`;
  if (to) return `until ${to}`;
  return null;
}

/** Pencil popover: when they lived at an address, or what a phone is for. Clearing a field unsets it. */
function EdgeDetailsEditor({
  relationshipId,
  kind,
  phoneKind,
  start,
  end,
}: {
  relationshipId: string;
  kind: "phone" | "home";
  phoneKind: PhoneKind | null;
  start: string | null;
  end: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState({ phoneKind, start: start?.slice(0, 10) ?? "", end: end?.slice(0, 10) ?? "" });
  const save = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: () =>
      graphService.updateRelationship(
        relationshipId,
        kind === "phone"
          ? { phoneKind: draft.phoneKind }
          : { dateObservedStart: draft.start || null, dateObservedEnd: draft.end || null }
      ),
    onSuccess: () => {
      toast.success("Saved");
      setOpen(false);
    },
    onError: (error) => toast.error(String(error)),
  });
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (next) setDraft({ phoneKind, start: start?.slice(0, 10) ?? "", end: end?.slice(0, 10) ?? "" });
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={kind === "phone" ? "Edit phone type" : "Edit when they lived here"}
          title={kind === "phone" ? "Phone type" : "When they lived here"}
          className="shrink-0 px-1.5 py-2 text-muted-foreground hover:text-foreground"
        >
          <Pencil size={12} />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 space-y-3 p-3 text-xs">
        {kind === "phone" ? (
          <label className="block space-y-1">
            <span className="text-muted-foreground">Phone type</span>
            <Select
              value={draft.phoneKind ?? "none"}
              onValueChange={(v) => setDraft({ ...draft, phoneKind: v === "none" ? null : (v as PhoneKind) })}
            >
              <SelectTrigger className="h-8 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none" className="text-xs">
                  Not known
                </SelectItem>
                {PHONE_KINDS.map((k) => (
                  <SelectItem key={k} value={k} className="text-xs capitalize">
                    {k}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
        ) : (
          <>
            <p className="text-muted-foreground">
              When they lived here. Leave either date empty if it isn&apos;t known.
            </p>
            <label className="block space-y-1">
              <span className="text-muted-foreground">From</span>
              <Input
                type="date"
                value={draft.start}
                onChange={(e) => setDraft({ ...draft, start: e.target.value })}
                className="h-8 text-xs"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-muted-foreground">Until</span>
              <Input
                type="date"
                value={draft.end}
                onChange={(e) => setDraft({ ...draft, end: e.target.value })}
                className="h-8 text-xs"
              />
            </label>
          </>
        )}
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button size="sm" className="h-7 text-xs" disabled={save.isPending} onClick={() => save.mutate()}>
            {save.isPending && <Loader2 size={12} className="mr-1.5 animate-spin" />}
            Save
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function Seg<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex overflow-hidden rounded-md border border-border">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          className={cn(
            "px-2 py-1 text-xs font-medium transition-colors",
            value === o.value ? "bg-primary/10 text-primary" : "text-muted-foreground hover:text-foreground"
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** "parent of Ivan Petrovich Sidorov", read from `entityId`'s side of the suggested edge. */
function suggestionPhrase(s: RelationshipSuggestion, entityId: string) {
  const outgoing = s.srcEntityId === entityId;
  const role = s.attributes?.role;
  if (s.relationshipType === "hasSelector") {
    return {
      relation: outgoing ? "may use" : "may belong to",
      otherId: outgoing ? s.dstEntityId : s.srcEntityId,
      otherName: (outgoing ? s.dstName : s.srcName) ?? "unknown",
    };
  }
  if (s.relationshipType === "livesAt") {
    return {
      relation: outgoing ? "may live at" : "may be the home of",
      otherId: outgoing ? s.dstEntityId : s.srcEntityId,
      otherName: (outgoing ? s.dstName : s.srcName) ?? "unknown",
    };
  }
  const relation = `${
    s.relationshipType === "familyOf" && role
      ? (outgoing ? role : (FAMILY_ROLE_INVERSE[role] ?? role)).replace("_", " / ")
      : humanize(s.relationshipType).toLowerCase()
  } of`;
  return {
    relation,
    otherId: outgoing ? s.dstEntityId : s.srcEntityId,
    otherName: (outgoing ? s.dstName : s.srcName) ?? "unknown",
  };
}

/** Suggested edges for this entity (e.g. a parent read from a patronymic): accept makes them real. */
export function RelationshipSuggestions({ entityId }: { entityId: string }) {
  const { data } = useRelationshipSuggestions(entityId);
  const resolve = useResolveRelationshipSuggestion();
  const suggestions = data?.data ?? [];
  if (suggestions.length === 0) return null;
  return (
    <div className="mb-3 rounded-lg border border-annotation/30 bg-annotation/[0.04] p-3">
      <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium">
        <Sparkles size={12} className="text-annotation" /> Suggested relationships
      </p>
      <ul className="space-y-1">
        {suggestions.map((s) => {
          const { relation, otherId, otherName } = suggestionPhrase(s, entityId);
          return (
            <li key={s.id} className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-muted-foreground">{relation}</span>
              <Link href={`/entities/${otherId}`} className="font-medium text-foreground hover:underline">
                {otherName}
              </Link>
              {s.explanation?.reason && (
                <span className="truncate rounded-full border border-annotation/30 bg-annotation/10 px-1.5 text-[11px] text-annotation">
                  {s.explanation.reason}
                </span>
              )}
              <span className="ml-auto flex items-center gap-1">
                <Button
                  size="sm"
                  disabled={resolve.isPending}
                  className="h-6 gap-1 px-2 text-[11px]"
                  onClick={() => resolve.mutate({ id: s.id, status: "confirmed" })}
                >
                  <Check size={11} /> Accept
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={resolve.isPending}
                  className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-destructive"
                  onClick={() => resolve.mutate({ id: s.id, status: "rejected" })}
                >
                  <X size={11} /> Reject
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
