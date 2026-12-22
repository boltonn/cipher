"use client";

import type { OrganizationTree, OrganizationTreeNode } from "@/features/organizations/types";
import { EmblemAvatar } from "@/features/emblems/components/entity-avatar";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";
import { cn } from "@/lib/utils";
import { BadgeCheck, ChevronDown, ChevronRight, CornerLeftUp, GitMerge, MoveDown, Users, X } from "lucide-react";
import { useState, type DragEvent, type MouseEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { TagChips } from "@/features/tags/components/tag-chips";
import { entityLabel } from "@/features/entities/lib/entity-label";

/** Above this many units, start with everything below the second level folded. */
const FOLD_ABOVE = 30;

/**
 * Connectors drawn by each child: its half of the bar over the siblings plus a drop line
 * (`after:` carries the drop). End children round the bar's corner; an only child gets no bar.
 */
const BRANCH = cn(
  "relative flex flex-col items-center px-1.5 pt-5 only:pt-0",
  "before:absolute before:top-0 before:right-1/2 before:h-5 before:w-1/2 before:border-t before:border-border",
  "after:absolute after:top-0 after:left-1/2 after:h-5 after:w-1/2 after:border-t after:border-l after:border-border",
  "first:before:border-0 first:after:rounded-tl-md last:after:border-0 last:before:border-r last:before:rounded-tr-md",
  "only:before:hidden only:after:hidden"
);
/** A row of sub-organizations, with the line dropping into it from the parent card. */
const CHILD_ROW =
  "relative flex justify-center pt-5 before:absolute before:top-0 before:left-1/2 before:h-5 before:border-l before:border-border";

export interface OrgIndex {
  byId: Map<string, OrganizationTreeNode>;
  children: Map<string, OrganizationTreeNode[]>;
  /** Members on the unit plus every unit below it (an edge count, so a person on two units counts twice). */
  subtreeMembers: Map<string, number>;
  depth: Map<string, number>;
}

export function indexTree(tree: OrganizationTree): OrgIndex {
  const byId = new Map(tree.nodes.map((n) => [n.entity.id, n]));
  const children = new Map<string, OrganizationTreeNode[]>();
  for (const node of tree.nodes) {
    if (!node.parentId) continue;
    children.set(node.parentId, [...(children.get(node.parentId) ?? []), node]);
  }
  const subtreeMembers = new Map<string, number>();
  const depth = new Map<string, number>();
  const walk = (id: string, level: number): number => {
    depth.set(id, level);
    const total = (children.get(id) ?? []).reduce(
      (sum, child) => sum + walk(child.entity.id, level + 1),
      byId.get(id)?.memberCount ?? 0
    );
    subtreeMembers.set(id, total);
    return total;
  };
  walk(tree.rootId, 0);
  return { byId, children, subtreeMembers, depth };
}

/** Root-first chain from the top of the tree down to `id`. */
export function pathTo(index: OrgIndex, id: string): OrganizationTreeNode[] {
  const path: OrganizationTreeNode[] = [];
  for (let node = index.byId.get(id); node; node = node.parentId ? index.byId.get(node.parentId) : undefined) {
    path.unshift(node);
  }
  return path;
}

/**
 * Top-down org chart: every unit is a clickable card, connected to its `subOrgOf` parent.
 * Selecting a unit is the parent's state -- it drives the people table underneath.
 */
/** Drag payload for people's links (comma-separated relationship ids) dropped on a chart card. */
export const PEOPLE_DRAG_TYPE = "application/x-cipher-people";

/** Hierarchy edits the chart can make; without them it only shows the structure. */
export interface OrgChartEdits {
  /** Put `unitIds` under `parentId` (each keeps one parent). */
  onMove: (unitIds: string[], parentId: string) => void;
  /** Fold the auto-created `sourceIds` into `targetId`. */
  onMerge: (sourceIds: string[], targetId: string) => void;
  /** Take `unitIds` out from under their parents. */
  onMakeTopLevel: (unitIds: string[]) => void;
  /** Point people's links (dragged from the People table) at this organization. */
  onMovePeople: (relationshipIds: string[], organizationId: string) => void;
  isPending: boolean;
}

/** Every sub-organization of `id`, at any depth. */
export function below(index: OrgIndex, id: string): Set<string> {
  const out = new Set<string>();
  const walk = (at: string) =>
    (index.children.get(at) ?? []).forEach((child) => {
      out.add(child.entity.id);
      walk(child.entity.id);
    });
  walk(id);
  return out;
}

/** Why `sources` can't go under `target`, or null when they can. */
function whyNotMove(index: OrgIndex, sources: string[], target: string): string | null {
  if (sources.includes(target)) return "An organization can't go under itself";
  if (sources.some((s) => below(index, s).has(target))) return "It's a sub-organization of what you're moving";
  if (sources.every((s) => index.byId.get(s)?.parentId === target && !index.byId.get(s)?.suggestionId))
    return "Already there";
  return null;
}

/** Why `sources` can't fold into `target`, or null when they can. */
function whyNotMerge(index: OrgIndex, sources: string[], target: string): string | null {
  if (sources.includes(target)) return "Pick another organization to merge into";
  const kept = sources.map((s) => index.byId.get(s)?.entity).find((e) => e && !e.isProvisional);
  return kept ? `${entityLabel(kept.displayName)} is established; only auto-created organizations merge away` : null;
}

const nameOf = (index: OrgIndex, id: string) => entityLabel(index.byId.get(id)?.entity.displayName ?? null);
const unitsLabel = (index: OrgIndex, ids: string[]) =>
  ids.length === 1 ? nameOf(index, ids[0]) : `${ids.length} organizations`;

export function OrgChart({
  tree,
  index,
  selectedId,
  onSelect,
  edits,
}: {
  tree: OrganizationTree;
  index: OrgIndex;
  selectedId: string;
  onSelect: (id: string) => void;
  edits?: OrgChartEdits;
}) {
  const [folded, setFolded] = useState<Set<string>>(
    () =>
      new Set(
        tree.nodes.length > FOLD_ABOVE
          ? tree.nodes.filter((n) => index.depth.get(n.entity.id) === 2).map((n) => n.entity.id)
          : []
      )
  );
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [dragging, setDragging] = useState<string[] | null>(null);
  const [overId, setOverId] = useState<string | null>(null);
  const [dropped, setDropped] = useState<{ sources: string[]; targetId: string } | null>(null);
  const onPath = new Set(pathTo(index, selectedId).map((n) => n.entity.id));
  const { data: avatars } = useEmblemAvatars(tree.nodes.map((n) => n.entity.id));
  // units that left the tree (merged away, made top level) drop out of the selection
  const selection = [...checked].filter((id) => index.byId.has(id));

  const toggle = (id: string) =>
    setFolded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const check = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const done = () => {
    setChecked(new Set());
    setDropped(null);
  };
  const move = (sources: string[], target: string) => {
    edits?.onMove(sources, target);
    done();
  };
  const merge = (sources: string[], target: string) => {
    edits?.onMerge(sources, target);
    done();
  };

  const dragProps = (id: string) =>
    edits && {
      draggable: true,
      onDragStart: (event: DragEvent) => {
        const sources = checked.has(id) ? selection : [id];
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", sources.join(","));
        setDragging(sources);
      },
      onDragEnd: () => {
        setDragging(null);
        setOverId(null);
      },
      onDragOver: (event: DragEvent) => {
        const isPeople = event.dataTransfer.types.includes(PEOPLE_DRAG_TYPE);
        if (!isPeople && (!dragging || dragging.includes(id))) return;
        event.preventDefault();
        setOverId(id);
      },
      onDragLeave: () => setOverId((prev) => (prev === id ? null : prev)),
      onDrop: (event: DragEvent) => {
        event.preventDefault();
        const people = event.dataTransfer.getData(PEOPLE_DRAG_TYPE);
        if (people) {
          edits.onMovePeople(people.split(","), id);
          setOverId(null);
          return;
        }
        if (dragging && !dragging.includes(id)) setDropped({ sources: dragging, targetId: id });
        setDragging(null);
        setOverId(null);
      },
    };

  const renderNode = (node: OrganizationTreeNode) => {
    const id = node.entity.id;
    const kids = index.children.get(id) ?? [];
    // a folded ancestor of the selected unit would hide the selection, so it stays open
    const isForcedOpen = onPath.has(id) && id !== selectedId;
    const isFolded = folded.has(id) && !isForcedOpen;
    const card = (
      <UnitCard
        node={node}
        emblemId={avatars?.[id]}
        totalMembers={index.subtreeMembers.get(id) ?? 0}
        childCount={isForcedOpen ? 0 : kids.length}
        isSelected={id === selectedId}
        isOnPath={onPath.has(id)}
        isFolded={isFolded}
        isChecked={checked.has(id)}
        isDropTarget={overId === id}
        isDragged={dragging?.includes(id) ?? false}
        canCheck={Boolean(edits)}
        showCheck={selection.length > 0}
        dragProps={dragProps(id) || undefined}
        onSelect={(event) => {
          if (edits && (event.ctrlKey || event.metaKey || event.shiftKey)) check(id);
          else onSelect(id);
        }}
        onCheck={() => check(id)}
        onToggle={() => toggle(id)}
      />
    );
    return (
      <li key={id} className={BRANCH}>
        {dropped?.targetId === id ? (
          <DropMenu
            index={index}
            sources={dropped.sources}
            targetId={id}
            onMove={() => move(dropped.sources, id)}
            onMerge={() => merge(dropped.sources, id)}
            onClose={() => setDropped(null)}
          >
            {card}
          </DropMenu>
        ) : (
          card
        )}
        {kids.length > 0 && !isFolded && <ul className={CHILD_ROW}>{kids.map(renderNode)}</ul>}
      </li>
    );
  };

  const root = index.byId.get(tree.rootId);
  if (!root) return null;
  return (
    <div className="space-y-3">
      {edits && (
        <SelectionBar
          index={index}
          selection={selection}
          isPending={edits.isPending}
          onMove={(target) => move(selection, target)}
          onMerge={(target) => merge(selection, target)}
          onMakeTopLevel={() => {
            edits.onMakeTopLevel(selection);
            done();
          }}
          onClear={done}
        />
      )}
      <div className="overflow-x-auto pb-2">
        <ul className="mx-auto flex w-max min-w-full justify-center">{renderNode(root)}</ul>
      </div>
    </div>
  );
}

/** What to do with units dropped on a card: move them under it or merge them into it. */
function DropMenu({
  index,
  sources,
  targetId,
  onMove,
  onMerge,
  onClose,
  children,
}: {
  index: OrgIndex;
  sources: string[];
  targetId: string;
  onMove: () => void;
  onMerge: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  const moveBlock = whyNotMove(index, sources, targetId);
  const mergeBlock = whyNotMerge(index, sources, targetId);
  const target = nameOf(index, targetId);
  return (
    <Popover open onOpenChange={(open) => !open && onClose()}>
      <PopoverAnchor asChild>
        <div>{children}</div>
      </PopoverAnchor>
      <PopoverContent side="bottom" className="w-72 p-1.5">
        <p className="px-2 pb-1.5 pt-1 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{unitsLabel(index, sources)}</span> onto{" "}
          <span className="font-medium text-foreground">{target}</span>
        </p>
        <MenuAction icon={MoveDown} label={`Move under ${target}`} blocked={moveBlock} onClick={onMove} />
        <MenuAction
          icon={GitMerge}
          label={`Merge into ${target}`}
          hint="Same organization: its names, mentions and links move over"
          blocked={mergeBlock}
          onClick={onMerge}
        />
      </PopoverContent>
    </Popover>
  );
}

function MenuAction({
  icon: Icon,
  label,
  hint,
  blocked,
  onClick,
}: {
  icon: typeof MoveDown;
  label: string;
  hint?: string;
  blocked: string | null;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={Boolean(blocked)}
      onClick={onClick}
      className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-accent disabled:pointer-events-none disabled:opacity-60"
    >
      <Icon size={14} className="mt-0.5 shrink-0 text-muted-foreground" />
      <span className="min-w-0">
        <span className="block truncate text-sm">{label}</span>
        {(blocked ?? hint) && <span className="block text-[11px] text-muted-foreground">{blocked ?? hint}</span>}
      </span>
    </button>
  );
}

/** The bar over the chart: how to edit, or what to do with the units checked. */
function SelectionBar({
  index,
  selection,
  isPending,
  onMove,
  onMerge,
  onMakeTopLevel,
  onClear,
}: {
  index: OrgIndex;
  selection: string[];
  isPending: boolean;
  onMove: (target: string) => void;
  onMerge: (target: string) => void;
  onMakeTopLevel: () => void;
  onClear: () => void;
}) {
  if (!selection.length)
    return (
      <p className="text-[11px] text-muted-foreground">
        Drag an organization onto another to make it a sub-organization or merge it · Ctrl-click or tick several to
        select them
      </p>
    );
  const targets = [...index.byId.values()].filter((n) => !selection.includes(n.entity.id));
  const hasParent = selection.some((id) => index.byId.get(id)?.parentId);
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-1.5">
      <span className="text-xs font-medium">{unitsLabel(index, selection)} selected</span>
      <TargetMenu
        icon={MoveDown}
        label="Move under"
        targets={targets}
        blockedFor={(target) => whyNotMove(index, selection, target)}
        disabled={isPending}
        onPick={onMove}
      />
      <TargetMenu
        icon={GitMerge}
        label="Merge into"
        targets={targets}
        blockedFor={(target) => whyNotMerge(index, selection, target)}
        disabled={isPending}
        onPick={onMerge}
      />
      <Button variant="ghost" size="sm" className="h-7" disabled={isPending || !hasParent} onClick={onMakeTopLevel}>
        <CornerLeftUp size={13} /> Make top level
      </Button>
      <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={onClear}>
        <X size={13} /> Clear
      </Button>
    </div>
  );
}

function TargetMenu({
  icon: Icon,
  label,
  targets,
  blockedFor,
  disabled,
  onPick,
}: {
  icon: typeof MoveDown;
  label: string;
  targets: OrganizationTreeNode[];
  blockedFor: (target: string) => string | null;
  disabled: boolean;
  onPick: (target: string) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="h-7" disabled={disabled}>
          <Icon size={13} /> {label}…
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-72 overflow-y-auto">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">{label}</DropdownMenuLabel>
        {targets.map((node) => {
          const blocked = blockedFor(node.entity.id);
          return (
            <DropdownMenuItem
              key={node.entity.id}
              disabled={Boolean(blocked)}
              title={blocked ?? undefined}
              onSelect={() => onPick(node.entity.id)}
            >
              <span className="truncate">{entityLabel(node.entity.displayName)}</span>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function UnitCard({
  node,
  emblemId,
  totalMembers,
  childCount,
  isSelected,
  isOnPath,
  isFolded,
  isChecked,
  isDropTarget,
  isDragged,
  canCheck,
  showCheck,
  dragProps,
  onSelect,
  onCheck,
  onToggle,
}: {
  node: OrganizationTreeNode;
  /** Its main emblem, shown before the name. */
  emblemId?: string;
  totalMembers: number;
  /** Sub-organizations the fold toggle hides; 0 hides the toggle. */
  childCount: number;
  isSelected: boolean;
  isOnPath: boolean;
  isFolded: boolean;
  isChecked: boolean;
  isDropTarget: boolean;
  isDragged: boolean;
  canCheck: boolean;
  /** Show every checkbox (something is checked), not only on hover. */
  showCheck: boolean;
  dragProps?: Record<string, unknown>;
  onSelect: (event: MouseEvent) => void;
  onCheck: () => void;
  onToggle: () => void;
}) {
  const FoldIcon = isFolded ? ChevronRight : ChevronDown;
  return (
    <div
      {...dragProps}
      className={cn(
        "group relative w-44 rounded-lg border bg-card text-left shadow-xs transition-colors",
        node.suggestionId && "border-dashed border-annotation/70 bg-annotation/5",
        isSelected
          ? "border-primary ring-2 ring-primary/25"
          : isOnPath
            ? "border-primary/40"
            : "border-border hover:border-primary/50",
        isChecked && "bg-primary/10",
        isDropTarget && "border-primary ring-2 ring-primary/50",
        isDragged && "opacity-50"
      )}
    >
      {canCheck && (
        <Checkbox
          checked={isChecked}
          onCheckedChange={onCheck}
          aria-label={`Select ${entityLabel(node.entity.displayName)}`}
          className={cn(
            "absolute -left-1.5 -top-1.5 z-10 size-4 bg-background",
            !showCheck && !isChecked && "opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
          )}
        />
      )}
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={isSelected}
        className="block w-full rounded-lg px-3 pb-2 pt-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="flex items-center gap-1">
          {emblemId && <EmblemAvatar emblemId={emblemId} fallback={null} className="mr-0.5 h-5 w-5" />}
          <span
            className={cn("truncate text-xs font-semibold", isSelected ? "text-primary" : "text-foreground")}
            title={entityLabel(node.entity.displayName)}
          >
            {entityLabel(node.entity.displayName)}
          </span>
          {node.entity.isVerified && <BadgeCheck size={12} className="shrink-0 text-primary" />}
        </span>
        {node.suggestionId || !node.tags.length ? (
          <span className="mt-0.5 block truncate text-[11px] text-muted-foreground first-letter:uppercase">
            {node.suggestionId ? (
              <span className="normal-case text-annotation">suggested · review below</span>
            ) : (
              "organization"
            )}
          </span>
        ) : (
          <TagChips tags={node.tags} targetType="entity" max={2} wrap={false} className="mt-1" />
        )}
        <span
          className="mt-1.5 flex items-center gap-1 text-[11px] tabular-nums text-muted-foreground"
          title={`${node.memberCount} ${node.memberCount === 1 ? "person" : "people"} here, ${totalMembers} with its sub-organizations`}
        >
          <Users size={11} className="shrink-0" />
          {totalMembers === node.memberCount ? (
            <span className="text-foreground">{node.memberCount}</span>
          ) : (
            <span>
              <span className="text-foreground">{totalMembers}</span> with sub-organizations
            </span>
          )}
          {node.connectedCount > 0 && <span className="ml-auto">+{node.connectedCount} linked</span>}
        </span>
      </button>
      {childCount > 0 && (
        <button
          type="button"
          onClick={onToggle}
          aria-label={isFolded ? `Show ${childCount} sub-organizations` : "Hide sub-organizations"}
          className="absolute -bottom-2.5 left-1/2 z-10 flex h-5 -translate-x-1/2 items-center gap-0.5 rounded-full border border-border bg-background px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
        >
          <FoldIcon size={11} />
          {isFolded && childCount}
        </button>
      )}
    </div>
  );
}
