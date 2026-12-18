"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { entitySourceHref, extractorLabel } from "@/features/entities/components/entity-sources";
import { useDetachSelector } from "@/features/entities/hooks/use-entities";
import type { EntitySummary, SelectorMention, SelectorSource } from "@/features/entities/types";
import { ArrowDownLeft, ArrowUpRight, Unlink } from "lucide-react";
import { mentionSearchHref } from "@/features/search/links";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn, humanize } from "@/lib/utils";
import { entityLabel } from "@/features/entities/lib/entity-label";

interface EntitySelectorsProps {
  /** Owning entity (person bridge id works too). */
  entityId: string;
  selectors: EntitySummary[];
  /** Per-selector normalized value + how many mentions carry it. */
  selectorMentions: SelectorMention[];
}

const linkChip =
  "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] tabular-nums text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground";

/** Extractors whose evidence is a span in body text (so many files open as a text search, not the sources list). */
const TEXT_EXTRACTORS = new Set(["nerd", "gliner", "selectors"]);

/**
 * Where the selector's value was found, labelled like the Sources section ("Pattern in text", "ID document", ...).
 * One file opens that file at the evidence; more open a text search (body text) or the selector's sources list.
 */
function SelectorSourceLinks({ selectorEntityId, match }: { selectorEntityId: string; match?: SelectorMention }) {
  const pathname = usePathname();
  const value = match?.normalizedValue ?? "";
  const isEmail = match?.selectorType === "email";
  const sourcesHref = `/entities/${selectorEntityId}#sources`;

  const groups = new Map<string, { label: string; isModel?: boolean; isText: boolean; parts: SelectorSource[] }>();
  for (const source of match?.sources ?? []) {
    if (isEmail && source.extractor === "email_headers") continue; // shown as sent / received
    const { label, isModel } = extractorLabel(source.extractor);
    const group = groups.get(label) ?? { label, isModel, isText: true, parts: [] };
    group.isText &&= TEXT_EXTRACTORS.has(source.extractor);
    group.parts.push(source);
    groups.set(label, group);
  }

  const chips: React.ReactNode[] = [];
  if (isEmail) {
    for (const [key, count, Icon] of [
      ["sent", match?.sentCount ?? 0, ArrowUpRight],
      ["received", match?.receivedCount ?? 0, ArrowDownLeft],
    ] as const) {
      if (count > 0)
        chips.push(
          <Link key={key} href={sourcesHref} className={linkChip}>
            <Icon size={11} />
            {count} {key}
          </Link>
        );
    }
  }
  for (const { label, isModel, isText, parts } of groups.values()) {
    const files = parts.reduce((sum, part) => sum + part.fileCount, 0);
    const only = parts.length === 1 && parts[0].fileCount === 1 ? parts[0] : null;
    const href = only?.fileId
      ? entitySourceHref({ fileId: only.fileId, focusOffset: only.focusOffset }, pathname)
      : isText && value
        ? mentionSearchHref(value, null, { inText: true })
        : sourcesHref;
    chips.push(
      <Tooltip key={label}>
        <TooltipTrigger asChild>
          <Link href={href} className={cn(linkChip, isModel && "text-annotation hover:text-annotation")}>
            {label}
            <span className="font-medium">{files}</span>
          </Link>
        </TooltipTrigger>
        <TooltipContent>{only?.fileId ? "Open the file" : `${files} files`}</TooltipContent>
      </Tooltip>
    );
  }
  if (chips.length === 0) return null;

  return <span className="flex flex-wrap items-center justify-end gap-1">{chips}</span>;
}

export function EntitySelectors({ entityId, selectors, selectorMentions }: EntitySelectorsProps) {
  const detach = useDetachSelector(entityId);
  const matchByEntity = new Map(selectorMentions.map((m) => [m.entityId, m]));
  const [unlinking, setUnlinking] = useState<EntitySummary | null>(null);

  if (selectors.length === 0) {
    return (
      <p className="text-[11px] italic text-muted-foreground">
        No selectors yet. Add a phone, email or handle to tie this to communications and records.
      </p>
    );
  }

  const meta = ENTITY_TYPE_META.selector;

  return (
    <ul className="divide-y divide-border/60 rounded-lg border border-border">
      {selectors.map((s) => {
        const match = matchByEntity.get(s.id);
        const kind = match?.selectorType ? SELECTOR_TYPE_META[match.selectorType] : undefined;
        const KindIcon = kind?.Icon || meta.Icon;
        const kindLabel = [kind?.label ?? "Selector", match?.selectorSubtype && humanize(match.selectorSubtype)]
          .filter(Boolean)
          .join(" · ");
        return (
          <li key={s.id}>
            <div className="flex items-center gap-3 px-3 py-1.5 text-xs">
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="flex shrink-0" aria-label={kindLabel}>
                    <KindIcon size={13} className={meta.textClass} />
                  </span>
                </TooltipTrigger>
                <TooltipContent>{kindLabel}</TooltipContent>
              </Tooltip>
              <Link
                href={`/entities/${s.id}`}
                className="min-w-0 flex-1 truncate font-mono text-foreground hover:text-primary hover:underline"
              >
                {entityLabel(s.displayName)}
              </Link>

              <div className="flex shrink-0 items-center gap-1">
                <SelectorSourceLinks selectorEntityId={s.id} match={match} />

                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      type="button"
                      aria-label={`Unlink ${entityLabel(s.displayName)}`}
                      disabled={detach.isPending}
                      onClick={() => setUnlinking(s)}
                      className="rounded p-1 text-muted-foreground opacity-60 transition-opacity hover:bg-foreground/10 hover:text-foreground hover:opacity-100 disabled:opacity-20"
                    >
                      <Unlink size={12} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>Unlink this selector</TooltipContent>
                </Tooltip>
              </div>
            </div>
          </li>
        );
      })}
      <ConfirmDialog
        open={!!unlinking}
        onOpenChange={(open) => !open && setUnlinking(null)}
        title="Unlink this selector?"
        description={
          <>
            <span className="font-medium text-foreground">{unlinking && entityLabel(unlinking.displayName)}</span> will
            no longer be linked here. The selector and where it was found are kept; to undo, add it again.
          </>
        }
        confirmLabel="Unlink"
        isPending={detach.isPending}
        onConfirm={() => unlinking && detach.mutate(unlinking.id, { onSettled: () => setUnlinking(null) })}
      />
    </ul>
  );
}
