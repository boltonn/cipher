"use client";

import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { Checkbox } from "@/components/ui/checkbox";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import { Switch } from "@/components/ui/switch";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import Link from "next/link";
import {
  BookOpen,
  ChevronDown,
  ChevronsLeft,
  Info,
  Loader2,
  Minus,
  Plus,
  type LucideIcon,
} from "lucide-react";
import { useRef, useState, type ReactNode } from "react";

/**
 * Shared pieces for both graph views: the slim top bar's buttons and the docked display
 * panel's sections and rows. Anything not obvious from its icon and label gets an info
 * button. Wrap in one `TooltipProvider`.
 */

export const CONTROL_HEIGHT = "h-8";

export function InfoHint({
  text,
  figure,
  className,
}: {
  text: ReactNode;
  /** a small made-up example drawing, shown above the text (info-figures.tsx) */
  figure?: ReactNode;
  className?: string;
}) {
  // A hover card, not a tooltip: it stays open while the pointer is on it, so links inside work.
  return (
    <HoverCard openDelay={150} closeDelay={120}>
      <HoverCardTrigger asChild>
        <span
          role="img"
          tabIndex={0}
          aria-label="What is this?"
          className={cn(
            "inline-flex shrink-0 text-muted-foreground/60 outline-none hover:text-foreground focus-visible:text-foreground",
            className
          )}
        >
          <Info size={12} />
        </span>
      </HoverCardTrigger>
      <HoverCardContent className="max-h-[70vh] w-72 overflow-y-auto text-xs leading-relaxed">
        <div className="flex flex-col gap-2">
          {figure && (
            <div className="rounded-md bg-background p-2">
              {figure}
              <p className="mt-1 text-[11px] italic text-muted-foreground">
                Example, not your data
              </p>
            </div>
          )}
          <div>{text}</div>
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}

interface ToolButtonProps {
  icon: LucideIcon;
  label: ReactNode;
  info: ReactNode;
  onClick: () => void;
  /** a toggle: pressed state */
  active?: boolean;
  /** amber, for AI/ML output (communities, outliers) */
  annotation?: boolean;
  className?: string;
}

/** An icon + label button, optionally a toggle, explained by its tooltip. */
export function ToolButton({
  icon: Icon,
  label,
  info,
  onClick,
  active,
  annotation,
  className,
}: ToolButtonProps) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onClick}
          aria-pressed={active}
          className={cn(
            "flex items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors",
            CONTROL_HEIGHT,
            annotation
              ? active
                ? "border-annotation bg-annotation/20 text-annotation"
                : "border-annotation/40 text-annotation hover:bg-annotation/10"
              : active
                ? "border-primary/50 bg-primary/15 text-primary"
                : "border-border text-muted-foreground hover:bg-muted hover:text-foreground",
            className
          )}
        >
          <Icon size={14} />
          {label}
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-72 text-xs leading-relaxed">
        {info}
      </TooltipContent>
    </Tooltip>
  );
}

/** A collapsible group in the display panel: icon, heading, info. */
export function PanelSection({
  icon: Icon,
  label,
  info,
  href,
  defaultOpen = true,
  children,
}: {
  icon: LucideIcon;
  label: string;
  /** what the section does, in an info button */
  info?: ReactNode;
  /** where the ontology explains what the section lists */
  href?: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="border-b border-border/60 last:border-b-0">
      <div className="flex items-center gap-1.5 px-3 py-2.5">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="flex flex-1 items-center gap-2 text-left text-xs font-semibold text-foreground"
        >
          <Icon size={14} className="text-muted-foreground" />
          {label}
        </button>
        {info && <InfoHint text={info} />}
        {href && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Link
                href={href}
                target="_blank"
                aria-label={`What each of the ${label.toLowerCase()} means, in the ontology`}
                className="text-muted-foreground/60 hover:text-foreground"
              >
                <BookOpen size={13} />
              </Link>
            </TooltipTrigger>
            <TooltipContent className="text-xs">
              What each means, in the ontology
            </TooltipContent>
          </Tooltip>
        )}
        <button
          type="button"
          aria-label={open ? `Collapse ${label}` : `Expand ${label}`}
          onClick={() => setOpen((v) => !v)}
          className="text-muted-foreground hover:text-foreground"
        >
          <ChevronDown
            size={14}
            className={cn("transition-transform", !open && "-rotate-90")}
          />
        </button>
      </div>
      {open && <div className="space-y-3 px-3 pb-3">{children}</div>}
    </section>
  );
}

export interface Choice<T extends string> {
  value: T;
  label: string;
  info?: string;
}

/** A labelled, full-width choice between a few options, e.g. Colour by: Kind | Community. */
export function ChoiceRow<T extends string>({
  label,
  info,
  value,
  options,
  onChange,
}: {
  label: string;
  info?: ReactNode;
  value: T;
  options: Choice<T>[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="space-y-1.5">
      <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
        {label}
        {info && <InfoHint text={info} />}
      </span>
      <ButtonGroup className="w-full">
        {options.map((option) => {
          const button = (
            <Button
              key={option.value}
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onChange(option.value)}
              aria-pressed={value === option.value}
              className={cn(
                "h-7 flex-1 border-border px-2 text-xs",
                value === option.value
                  ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                  : "bg-muted/40 text-muted-foreground hover:text-foreground"
              )}
            >
              {option.label}
            </Button>
          );
          return option.info ? (
            <Tooltip key={option.value}>
              <TooltipTrigger asChild>{button}</TooltipTrigger>
              <TooltipContent className="max-w-64 text-xs leading-relaxed">
                {option.info}
              </TooltipContent>
            </Tooltip>
          ) : (
            button
          );
        })}
      </ButtonGroup>
    </div>
  );
}

/** One on/off row: a checkbox (part of a list) or a switch (a setting), with optional icon and count. */
export function ToggleRow({
  control = "checkbox",
  checked,
  indeterminate,
  onCheckedChange,
  icon: Icon,
  iconColor,
  label,
  count,
  info,
  infoFigure,
  disabled,
  className,
}: {
  control?: "checkbox" | "switch";
  checked: boolean;
  indeterminate?: boolean;
  onCheckedChange: (checked: boolean) => void;
  icon?: LucideIcon;
  iconColor?: string;
  label: ReactNode;
  count?: number;
  info?: ReactNode;
  /** a small example drawing for the info button */
  infoFigure?: ReactNode;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex items-center gap-2 text-xs",
        !checked && !indeterminate && "text-muted-foreground",
        className
      )}
    >
      <label className="flex min-w-0 flex-1 items-center gap-2">
        {control === "checkbox" && (
          <Checkbox
            checked={indeterminate ? "indeterminate" : checked}
            onCheckedChange={(v) => onCheckedChange(v === true)}
            disabled={disabled}
          />
        )}
        {Icon && (
          <Icon
            size={13}
            className="shrink-0"
            style={iconColor ? { color: iconColor } : undefined}
          />
        )}
        <span className="truncate">{label}</span>
      </label>
      {info && <InfoHint text={info} figure={infoFigure} />}
      {count !== undefined && (
        <span className="tabular-nums text-[11px] text-muted-foreground">
          {count.toLocaleString()}
        </span>
      )}
      {control === "switch" && (
        <Switch
          size="sm"
          checked={checked}
          onCheckedChange={onCheckedChange}
          disabled={disabled}
        />
      )}
    </div>
  );
}

export interface PanelTab {
  id: string;
  label: string;
  icon: LucideIcon;
  /** amber heading: model output */
  annotation?: boolean;
  content: ReactNode;
}

interface SidePanelProps {
  tabs: PanelTab[];
  active: string;
  onActiveChange: (id: string) => void;
  collapsed: boolean;
  onCollapsedChange: (collapsed: boolean) => void;
}

/**
 * The docked, collapsible left panel. One tab shows as a titled panel; several as tabs.
 * Collapsed, it is a strip of tab icons.
 */
const PANEL_WIDTH = { min: 240, initial: 288, max: 640 };

export function GraphSidePanel({
  tabs,
  active,
  onActiveChange,
  collapsed,
  onCollapsedChange,
}: SidePanelProps) {
  const current = tabs.find((tab) => tab.id === active) ?? tabs[0];
  const [width, setWidth] = useState(PANEL_WIDTH.initial);
  const dragFrom = useRef(width);
  if (collapsed) {
    return (
      <aside className="flex w-11 shrink-0 flex-col items-center gap-1 rounded-xl border border-border bg-card py-2">
        {tabs.map((tab) => (
          <Tooltip key={tab.id}>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={tab.label}
                onClick={() => {
                  onActiveChange(tab.id);
                  onCollapsedChange(false);
                }}
                className={cn(
                  "flex size-8 items-center justify-center rounded-md hover:bg-muted",
                  tab.annotation ? "text-annotation" : "text-muted-foreground"
                )}
              >
                <tab.icon size={16} />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right" className="text-xs">
              {tab.label}
            </TooltipContent>
          </Tooltip>
        ))}
      </aside>
    );
  }
  return (
    <div className="flex shrink-0">
      <aside
        style={{ width }}
        className="flex shrink-0 flex-col overflow-hidden rounded-xl border border-border bg-card"
      >
        <div className="flex items-center gap-0.5 border-b border-border/60 p-1">
          {tabs.length === 1 ? (
            <span className="flex flex-1 items-center gap-2 px-2 text-xs font-semibold text-foreground">
              <current.icon size={14} className="text-muted-foreground" />
              {current.label}
            </span>
          ) : (
            tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => onActiveChange(tab.id)}
                aria-pressed={tab.id === current.id}
                className={cn(
                  "flex flex-1 items-center justify-center gap-1.5 rounded-md px-1.5 py-1.5 text-xs font-medium transition-colors",
                  tab.id === current.id
                    ? "bg-muted text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                  tab.annotation && "text-annotation"
                )}
              >
                <tab.icon size={13} />
                {tab.label}
              </button>
            ))
          )}
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label="Collapse panel"
                onClick={() => onCollapsedChange(true)}
                className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <ChevronsLeft size={14} />
              </button>
            </TooltipTrigger>
            <TooltipContent className="text-xs">Collapse panel</TooltipContent>
          </Tooltip>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">{current.content}</div>
      </aside>
      <DragHandle
        orientation="vertical"
        label="Drag to widen the panel"
        onDragStart={() => {
          dragFrom.current = width;
        }}
        onDrag={(delta) =>
          setWidth(
            Math.min(
              PANEL_WIDTH.max,
              Math.max(PANEL_WIDTH.min, dragFrom.current + delta)
            )
          )
        }
      />
    </div>
  );
}

/**
 * A number with − / + buttons. Clicks are batched: `onCommit` fires once the user pauses, and a
 * typed value commits on Enter or blur -- so a refetching filter isn't hit on every tick.
 */
export function NumberStepper({
  value,
  onCommit,
  min = 0,
  max = 9999,
  label,
}: {
  value: number;
  onCommit: (value: number) => void;
  min?: number;
  max?: number;
  label: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const shown = draft ?? String(value);
  const clamp = (n: number) => Math.min(max, Math.max(min, Math.round(n)));
  const commit = (raw: string) => {
    if (timer.current) clearTimeout(timer.current);
    const n = Number(raw);
    setDraft(null);
    if (Number.isFinite(n) && clamp(n) !== value) onCommit(clamp(n));
  };
  const step = (delta: number) => {
    const next = String(clamp((Number(shown) || 0) + delta));
    setDraft(next);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => commit(next), 500);
  };
  const button =
    "flex w-7 items-center justify-center text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40";
  return (
    <div className="flex h-7 items-stretch overflow-hidden rounded-md border border-border">
      <button
        type="button"
        aria-label={`Lower ${label}`}
        onClick={() => step(-1)}
        disabled={Number(shown) <= min}
        className={button}
      >
        <Minus size={12} />
      </button>
      <input
        aria-label={label}
        inputMode="numeric"
        value={shown}
        onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
        onKeyDown={(e) => e.key === "Enter" && commit(shown)}
        onBlur={() => draft !== null && commit(shown)}
        className="w-10 border-x border-border bg-transparent text-center text-xs tabular-nums outline-none"
      />
      <button
        type="button"
        aria-label={`Raise ${label}`}
        onClick={() => step(1)}
        disabled={Number(shown) >= max}
        className={button}
      >
        <Plus size={12} />
      </button>
    </div>
  );
}

/**
 * A thin bar you drag to resize a neighbour. Reports how far the pointer moved since the
 * drag began, so the caller adds it to the size it had at the start.
 */
export function DragHandle({
  orientation,
  label,
  onDragStart,
  onDrag,
}: {
  /** "vertical" = a bar between side-by-side panes (drag left / right) */
  orientation: "vertical" | "horizontal";
  label: string;
  onDragStart: () => void;
  onDrag: (delta: number) => void;
}) {
  const vertical = orientation === "vertical";
  return (
    <div
      role="separator"
      aria-orientation={vertical ? "vertical" : "horizontal"}
      aria-label={label}
      title={label}
      onPointerDown={(e) => {
        e.preventDefault(); // no text selection while dragging
        const origin = vertical ? e.clientX : e.clientY;
        const target = e.currentTarget;
        target.setPointerCapture(e.pointerId);
        onDragStart();
        const move = (ev: PointerEvent) =>
          onDrag((vertical ? ev.clientX : ev.clientY) - origin);
        const up = () => {
          target.removeEventListener("pointermove", move);
          target.removeEventListener("pointerup", up);
        };
        target.addEventListener("pointermove", move);
        target.addEventListener("pointerup", up);
      }}
      className={cn(
        "group flex shrink-0 touch-none items-center justify-center",
        vertical ? "w-2 cursor-col-resize" : "h-4 w-full cursor-row-resize"
      )}
    >
      <span
        className={cn(
          "rounded-full bg-border transition-colors group-hover:bg-primary/60",
          vertical ? "h-10 w-0.5" : "h-1 w-16"
        )}
      />
    </div>
  );
}

/** The top row of a checklist: one checkbox that ticks or unticks everything below it. */
export function SelectAll({
  label,
  allOn,
  noneOn,
  onChange,
}: {
  label: string;
  allOn: boolean;
  noneOn: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <ToggleRow
      checked={allOn}
      indeterminate={!allOn && !noneOn}
      onCheckedChange={() => onChange(!allOn)}
      label={<span className="font-medium text-foreground">{label}</span>}
      className="border-b border-border/60 pb-2"
    />
  );
}

/**
 * Drawn over a canvas while it loads or refreshes: the graph dims a little and a badge with a
 * spinner sits centred at the top. Both only fade or rotate a layer, so they stay smooth while
 * the page is busy building the graph.
 */
export function LoadingRing({
  active,
  label = "Loading graph",
}: {
  active: boolean;
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-label={active ? label : undefined}
      className={cn(
        "pointer-events-none absolute inset-0 z-20 rounded-xl bg-background/40 transition-opacity duration-300",
        active ? "opacity-100" : "opacity-0"
      )}
    >
      {active && (
        <span className="absolute left-1/2 top-3 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-xs text-muted-foreground shadow-md">
          <Loader2 size={13} className="animate-spin text-primary" />
          {label}…
        </span>
      )}
    </div>
  );
}
