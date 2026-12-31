"use client";

import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { ChevronDown, ChevronRight, Plus, X, type LucideIcon } from "lucide-react";
import { createContext, Fragment, type ReactNode, useState } from "react";

/**
 * True inside a filter pill's popover: a picker there shows its search and list in place (`EntityPicker`
 * reads it), so the pill opens straight onto the search instead of onto a second field to click.
 */
export const InFilterPopover = createContext(false);

/**
 * A page's filter row: whole pills that wrap as units, never a label split from its control. With a search bar in the
 * row, the pills take its height.
 */
export function FilterBar({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn("group/filters flex flex-wrap items-center gap-1.5 has-data-[slot=search-bar]:gap-2", className)}
    >
      {children}
    </div>
  );
}

/** As tall and round as the search bar in the same `FilterBar`. */
const BESIDE_SEARCH =
  "group-has-data-[slot=search-bar]/filters:h-10 group-has-data-[slot=search-bar]/filters:rounded-lg";

const PILL_TINT = {
  primary: "border-primary/30 bg-primary/10 text-primary",
  annotation: "border-annotation/40 bg-annotation/10 text-annotation",
};

/**
 * One filter as one button -- "Type: Email, PDF ▾" -- set (a `summary`), it is tinted and shows × to clear.
 * `menu` pills open a dropdown menu of choices (`FilterChoice`, `FilterTree`, menu items); the others open a
 * popover for free-form controls (an entity picker, a calendar, a number). `tone="annotation"` tints AI/ML.
 */
export function FilterPill({
  label,
  icon: Icon,
  summary,
  active,
  onClear,
  title,
  tone = "primary",
  menu = false,
  defaultOpen = false,
  contentClassName,
  children,
}: {
  label: string;
  icon?: LucideIcon;
  /** what is chosen, in words; omit when the filter is unset */
  summary?: ReactNode;
  /** tinted as set; defaults to having a `summary` (false for a sort order, which always has one) */
  active?: boolean;
  onClear?: () => void;
  title?: string;
  tone?: "primary" | "annotation";
  /** the choices are dropdown menu items */
  menu?: boolean;
  /** open as soon as it appears (a filter just added from "+ Filter") */
  defaultOpen?: boolean;
  contentClassName?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const hasSummary = summary != null && summary !== false;
  const isSet = active ?? hasSummary;
  const triggerClass = cn(
    "flex h-full min-w-0 items-center gap-1.5 rounded-[inherit] px-2 outline-none group-has-data-[slot=search-bar]/filters:px-3 hover:bg-foreground/5",
    isSet && onClear && "rounded-r-none pr-1",
    !isSet && "hover:text-foreground"
  );
  const face = (
    <>
      {Icon && <Icon className="h-3 w-3 shrink-0" />}
      <span className={cn("shrink-0", hasSummary && "opacity-70")}>{label}</span>
      {hasSummary && <span className={cn("min-w-0 truncate", !isSet && "text-foreground")}>{summary}</span>}
      <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
    </>
  );

  return (
    <span
      title={title}
      className={cn(
        "flex h-7 max-w-80 items-center rounded-md border text-xs font-medium has-focus-visible:ring-2 has-focus-visible:ring-ring/50",
        BESIDE_SEARCH,
        isSet ? PILL_TINT[tone] : "border-border text-muted-foreground"
      )}
    >
      {menu ? (
        <DropdownMenu open={open} onOpenChange={setOpen}>
          <DropdownMenuTrigger className={triggerClass}>{face}</DropdownMenuTrigger>
          <DropdownMenuContent align="start" className={cn("w-56", contentClassName)}>
            {children}
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger className={triggerClass}>{face}</PopoverTrigger>
          <PopoverContent align="start" className={cn("w-64 p-0", contentClassName)}>
            <InFilterPopover value>{children}</InFilterPopover>
          </PopoverContent>
        </Popover>
      )}
      {isSet && onClear && (
        <button
          type="button"
          aria-label={`Clear ${label}`}
          onClick={onClear}
          className="flex h-full items-center rounded-r-md group-has-data-[slot=search-bar]/filters:rounded-r-lg px-1.5 outline-none group-has-data-[slot=search-bar]/filters:px-2.5 hover:bg-foreground/5 focus-visible:bg-foreground/10"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </span>
  );
}

export interface FilterOption<T> {
  value: T;
  label: string;
  Icon?: LucideIcon;
  /** colour for the icon (an entity type's text class) */
  iconClass?: string;
  title?: string;
}

/** A single choice as menu radio items, inside a `menu` `FilterPill` (sort order, one type). */
export function FilterChoice<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: FilterOption<T>[];
  onChange: (value: T) => void;
}) {
  return (
    <DropdownMenuRadioGroup value={value} onValueChange={(next) => onChange(next as T)}>
      {options.map((option) => (
        <DropdownMenuRadioItem key={option.value} value={option.value} title={option.title} className="text-xs">
          {option.Icon && <option.Icon size={12} className={option.iconClass} />}
          {option.label}
        </DropdownMenuRadioItem>
      ))}
    </DropdownMenuRadioGroup>
  );
}

/** One choice of a `FilterTree`: a group (with `children`, e.g. Documents ▸ PDF) or a single value. */
export interface FilterTreeNode {
  value: string;
  label: string;
  Icon?: LucideIcon;
  count?: number;
  title?: string;
  children?: { value: string; label: string; Icon?: LucideIcon; count?: number }[];
}

/** What a tree has ticked: whole groups (or flat values), and single children of partly ticked groups. */
export interface FilterTreeSelection {
  groups: string[];
  items: string[];
}

type CheckState = "on" | "off" | "partial";

function nodeState(node: FilterTreeNode, selection: FilterTreeSelection): CheckState {
  if (selection.groups.includes(node.value)) return "on";
  return node.children?.some((child) => selection.items.includes(child.value)) ? "partial" : "off";
}

/** Tick or untick a whole group (its single children go with it). */
export function toggleTreeGroup(node: FilterTreeNode, selection: FilterTreeSelection): FilterTreeSelection {
  const childValues = new Set(node.children?.map((child) => child.value));
  const items = selection.items.filter((item) => !childValues.has(item));
  return nodeState(node, selection) === "on"
    ? { groups: selection.groups.filter((group) => group !== node.value), items }
    : { groups: [...selection.groups, node.value], items };
}

/** Tick or untick one child: a whole group splits into its other children; all children ticked become the group. */
export function toggleTreeItem(
  node: FilterTreeNode,
  item: string,
  selection: FilterTreeSelection
): FilterTreeSelection {
  const children = node.children?.map((child) => child.value) ?? [];
  const groups = selection.groups.filter((group) => group !== node.value);
  let items = selection.groups.includes(node.value)
    ? [...selection.items, ...children.filter((child) => child !== item)]
    : selection.items.includes(item)
      ? selection.items.filter((other) => other !== item)
      : [...selection.items, item];
  if (children.length && children.every((child) => items.includes(child))) {
    items = items.filter((other) => !children.includes(other));
    return { groups: [...groups, node.value], items };
  }
  return { groups, items };
}

/** The chosen rows in words: whole groups by name, single children by theirs. */
export function treeSummary(nodes: FilterTreeNode[], selection: FilterTreeSelection): string | undefined {
  const labels = nodes.flatMap((node) =>
    selection.groups.includes(node.value)
      ? [node.label]
      : (node.children ?? []).filter((child) => selection.items.includes(child.value)).map((child) => child.label)
  );
  if (!labels.length) return undefined;
  return labels.length > 2 ? `${labels.slice(0, 2).join(", ")} +${labels.length - 2}` : labels.join(", ");
}

const keepOpen = (event: Event) => event.preventDefault();

function Count({ value, className }: { value?: number; className?: string }) {
  return value == null ? null : (
    <span className={cn("ml-auto pl-3 text-[11px] tabular-nums text-muted-foreground", className)}>
      {value.toLocaleString()}
    </span>
  );
}

/**
 * Any-of choices as menu checkboxes with counts, inside a `menu` `FilterPill`. A group with several children has an
 * arrow that shows them below it (Documents ▾ PDF, DOCX ...), so one filetype can be picked within it.
 */
export function FilterTree({
  nodes,
  selection,
  onChange,
  heading,
  footer = true,
}: {
  nodes: FilterTreeNode[];
  selection: FilterTreeSelection;
  onChange: (selection: FilterTreeSelection) => void;
  heading?: string;
  /** Select all / Clear at the bottom */
  footer?: boolean;
}) {
  const isEmpty = !selection.groups.length && !selection.items.length;
  const isAll = nodes.every((node) => selection.groups.includes(node.value));
  /** The groups opened or closed by hand; the others show their children while only some are ticked. */
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const hasTypes = nodes.some((node) => (node.children?.length ?? 0) > 1);

  return (
    <>
      {heading && <DropdownMenuLabel className="text-[11px] font-normal">{heading}</DropdownMenuLabel>}
      <div className="max-h-80 overflow-y-auto">
        {nodes.map((node) => {
          const state = nodeState(node, selection);
          const children = node.children ?? [];
          const isOpen = opened[node.value] ?? state === "partial";
          return (
            <Fragment key={node.value}>
              <div className="flex items-center">
                <DropdownMenuCheckboxItem
                  checked={state === "partial" ? "indeterminate" : state === "on"}
                  onCheckedChange={() => onChange(toggleTreeGroup(node, selection))}
                  onSelect={keepOpen}
                  title={node.title}
                  className="min-w-0 flex-1 text-xs"
                >
                  {node.Icon && <node.Icon size={12} className="text-muted-foreground" />}
                  {node.label}
                  {children.length === 1 && children[0].label !== node.label && (
                    <span className="text-[11px] text-muted-foreground">{children[0].label}</span>
                  )}
                  <Count value={node.count} />
                </DropdownMenuCheckboxItem>
                {hasTypes &&
                  (children.length > 1 ? (
                    <DropdownMenuItem
                      aria-label={`${isOpen ? "Hide" : "Show"} the types of ${node.label}`}
                      aria-expanded={isOpen}
                      title={isOpen ? "Hide the types" : "Choose single types"}
                      onSelect={(event) => {
                        keepOpen(event);
                        setOpened({ ...opened, [node.value]: !isOpen });
                      }}
                      className="size-7 shrink-0 justify-center p-0 text-muted-foreground"
                    >
                      <ChevronRight className={cn("size-3.5 transition-transform", isOpen && "rotate-90")} />
                    </DropdownMenuItem>
                  ) : (
                    <span className="size-7 shrink-0" />
                  ))}
              </div>
              {isOpen &&
                children.length > 1 &&
                children.map((child) => (
                  <DropdownMenuCheckboxItem
                    key={child.value}
                    checked={state === "on" || selection.items.includes(child.value)}
                    onCheckedChange={() => onChange(toggleTreeItem(node, child.value, selection))}
                    onSelect={keepOpen}
                    className={cn("pl-7 text-xs", hasTypes && "mr-7")}
                  >
                    {child.Icon && <child.Icon size={12} className="text-muted-foreground" />}
                    {child.label}
                    <Count value={child.count} />
                  </DropdownMenuCheckboxItem>
                ))}
            </Fragment>
          );
        })}
      </div>
      {footer && nodes.length > 1 && (
        <>
          <DropdownMenuSeparator />
          <div className="flex items-center justify-between">
            <DropdownMenuItem
              disabled={isAll}
              onSelect={(event) => {
                keepOpen(event);
                onChange({ groups: nodes.map((node) => node.value), items: [] });
              }}
              className="text-xs font-medium text-primary"
            >
              Select all
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={isEmpty}
              onSelect={(event) => {
                keepOpen(event);
                onChange({ groups: [], items: [] });
              }}
              className="text-xs text-muted-foreground"
            >
              Clear
            </DropdownMenuItem>
          </div>
        </>
      )}
    </>
  );
}

/** An on/off filter as a pill ("Suggested only"), tinted while on. */
export function FilterToggle({
  label,
  icon: Icon,
  pressed,
  onPressedChange,
  title,
  tone = "primary",
}: {
  label: string;
  icon?: LucideIcon;
  pressed: boolean;
  onPressedChange: (pressed: boolean) => void;
  title?: string;
  tone?: "primary" | "annotation";
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      title={title}
      onClick={() => onPressedChange(!pressed)}
      className={cn(
        "flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs font-medium",
        BESIDE_SEARCH,
        pressed ? PILL_TINT[tone] : "border-border text-muted-foreground hover:text-foreground"
      )}
    >
      {Icon && <Icon className="h-3 w-3 shrink-0" />}
      {label}
    </button>
  );
}

/** "+ Filter": adds one of the filters not shown yet as a pill. */
export function AddFilterMenu<K extends string>({
  options,
  onAdd,
}: {
  options: FilterOption<K>[];
  onAdd: (key: K) => void;
}) {
  if (!options.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className={cn(
          "flex h-7 items-center gap-1 rounded-md border border-dashed border-border px-2 text-xs font-medium text-muted-foreground hover:text-foreground",
          BESIDE_SEARCH
        )}
      >
        <Plus className="h-3 w-3" /> Filter
      </DropdownMenuTrigger>
      {/* keep focus where it lands, so the added pill can open instead of closing on the menu's return focus */}
      <DropdownMenuContent align="start" className="w-48" onCloseAutoFocus={(event) => event.preventDefault()}>
        {options.map((option) => (
          <DropdownMenuItem
            key={option.value}
            title={option.title}
            onSelect={() => onAdd(option.value)}
            className="text-xs"
          >
            {option.Icon && <option.Icon size={12} className={option.iconClass} />}
            {option.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** "Clear all" at the end of a filter row, shown only when something is set. */
export function ClearFilters({ onClear }: { onClear: () => void }) {
  return (
    <button
      type="button"
      onClick={onClear}
      className={cn(
        "h-7 rounded-md px-2 text-xs font-medium text-muted-foreground hover:text-foreground",
        BESIDE_SEARCH
      )}
    >
      Clear all
    </button>
  );
}
