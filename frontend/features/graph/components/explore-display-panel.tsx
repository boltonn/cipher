"use client";

import { Fragment } from "react";
import { DatePicker } from "@/components/date-picker";
import { Button } from "@/components/ui/button";
import { GRAPH_NODE_TYPE_META } from "@/features/entities/components/entity-type-meta";
import {
  GRAPH_NODE_TYPES,
  type RelationshipType,
  type TraversalDirection,
} from "@/features/entities/types";
import {
  ChoiceRow,
  InfoHint,
  NumberStepper,
  PanelSection,
  SelectAll,
  ToggleRow,
  type Choice,
} from "@/features/graph/components/graph-controls";
import { ConsolidateFigure } from "@/features/graph/components/info-figures";
import {
  countSelectorTypes,
  SelectorTypeRows,
} from "@/features/graph/components/selector-type-rows";
import { RelationshipBullets } from "@/features/graph/components/relationship-bullets";
import { CommunityLegend } from "@/features/graph/components/graph-legend";
import type { LabelsMode } from "@/features/graph/components/network-canvas";
import {
  EMPTY_GRAPH_FILTERS,
  type ColorMode,
  type GraphFilters,
  type SizeMode,
} from "@/features/graph/hooks/use-graph-explore";
import {
  LAYOUT_KINDS,
  LAYOUT_LABELS,
  type LayoutKind,
} from "@/features/graph/lib/graph-layouts";
import {
  LAYER_TYPES,
  RELATIONSHIP_LAYERS,
} from "@/features/graph/lib/relationship-layers";
import { humanize } from "@/lib/utils";
import {
  CircleDot,
  Eye,
  Filter,
  LayoutGrid,
  Paintbrush,
  Play,
  RotateCw,
  Spline,
  X,
} from "lucide-react";
import type Graph from "graphology";

export const COLOR_OPTIONS: Choice<ColorMode>[] = [
  {
    value: "type",
    label: "Kind",
    info: "Person, organization, address… each has its own colour (the icons under Nodes).",
  },
  {
    value: "community",
    label: "Community",
    info: "Groups of nodes that are densely connected to each other.",
  },
];

export const SIZE_OPTIONS: Choice<SizeMode>[] = [
  {
    value: "degree",
    label: "Connections",
    info: "Bigger = connected to more nodes.",
  },
  {
    value: "importance",
    label: "Importance",
    info: "Bigger = more important (PageRank): connected to other well-connected nodes.",
  },
];

export const LABEL_OPTIONS: Choice<LabelsMode>[] = [
  {
    value: "all",
    label: "Auto",
    info: "Label as many nodes as fit without overlapping; biggest first.",
  },
  {
    value: "hover",
    label: "On hover",
    info: "Only label the node under the pointer and the selection.",
  },
  { value: "off", label: "Off", info: "No labels." },
];

/** Types the checklist offers; anything outside a layer (co-mentions) is never drawn once a filter is set. */

type Density = "few" | "some" | "many";
const DENSITY_VALUES: Record<Density, number> = {
  few: 0.3,
  some: 0.8,
  many: 2,
};
const DENSITY_OPTIONS: Choice<Density>[] = [
  { value: "few", label: "Few" },
  { value: "some", label: "Some" },
  { value: "many", label: "Many" },
];
const densityChoice = (density: number): Density =>
  density < 0.55 ? "few" : density < 1.4 ? "some" : "many";

const DIRECTIONS: Choice<TraversalDirection>[] = [
  { value: "both", label: "Both" },
  { value: "out", label: "Outgoing" },
  { value: "in", label: "Incoming" },
];

const LAYOUT_INFO: Record<LayoutKind, string> = {
  force: "Connected nodes pull together, unconnected ones push apart.",
  circular: "Every node on one circle.",
  circlepack: "Nodes packed together by community.",
  scatter: "Random positions: a neutral start for dragging nodes around.",
};

/** Tick or untick `value` (lists name exactly what is shown; empty = nothing). */
const toggled = <T,>(shown: T[], value: T): T[] =>
  shown.includes(value) ? shown.filter((v) => v !== value) : [...shown, value];

const withAll = <T,>(shown: T[], values: T[], on: boolean): T[] =>
  on
    ? [...new Set([...shown, ...values])]
    : shown.filter((v) => !values.includes(v));

const isShown = <T,>(shown: T[], value: T) => shown.includes(value);

export interface ExploreDisplayProps {
  graph: Graph | undefined;
  hiddenIds: ReadonlySet<string>;
  timeHiddenIds: ReadonlySet<string>;
  filters: GraphFilters;
  onFiltersChange: (next: GraphFilters) => void;
  colorMode: ColorMode;
  onColorModeChange: (m: ColorMode) => void;
  sizeMode: SizeMode;
  onSizeModeChange: (m: SizeMode) => void;
  labelsMode: LabelsMode;
  onLabelsModeChange: (m: LabelsMode) => void;
  labelDensity: number;
  onLabelDensityChange: (v: number) => void;
  layout: LayoutKind;
  onLayoutChange: (k: LayoutKind) => void;
  onRelayout: () => void;
  liveLayout: boolean;
  onToggleLiveLayout: () => void;
  hiddenCount: number;
  onUnhideAll: () => void;
}

/** The explore view's display panel: what to show, how to draw it, how to narrow it down. */
export function ExploreDisplayPanel(props: ExploreDisplayProps) {
  const { filters, onFiltersChange, graph } = props;
  const set = <K extends keyof GraphFilters>(key: K, value: GraphFilters[K]) =>
    onFiltersChange({ ...filters, [key]: value });

  const counts = new Map<string, number>();
  graph?.forEachNode((node, attrs) => {
    if (props.hiddenIds.has(node) || props.timeHiddenIds.has(node)) return;
    const type = attrs.entityType as string;
    counts.set(type, (counts.get(type) ?? 0) + 1);
  });
  const selectorCounts = countSelectorTypes(
    graph,
    (node) => !props.hiddenIds.has(node) && !props.timeHiddenIds.has(node)
  );
  const relCounts = new Map<string, number>();
  graph?.forEachEdge((_edge, attrs) => {
    const type = attrs.relationshipType as string;
    relCounts.set(type, (relCounts.get(type) ?? 0) + 1);
  });

  return (
    <div>
      <PanelSection
        icon={CircleDot}
        label="Nodes"
        href="/docs/ontology#entity-types"
      >
        <SelectAll
          label="All kinds"
          allOn={
            filters.includeEvents &&
            filters.entityTypes.length === GRAPH_NODE_TYPES.length &&
            filters.hiddenSelectorTypes.length === 0
          }
          noneOn={filters.entityTypes.length === 0 && !filters.includeEvents}
          onChange={(on) =>
            onFiltersChange({
              ...filters,
              entityTypes: on ? [...GRAPH_NODE_TYPES] : [],
              hiddenSelectorTypes: on ? [] : filters.hiddenSelectorTypes,
              includeEvents: on,
            })
          }
        />
        <div className="space-y-2">
          {GRAPH_NODE_TYPES.map((type) => {
            const meta = GRAPH_NODE_TYPE_META[type];
            const isEvent = type === "event";
            const checked = isEvent
              ? filters.includeEvents && isShown(filters.entityTypes, type)
              : isShown(filters.entityTypes, type);
            return (
              <Fragment key={type}>
                <ToggleRow
                  checked={checked}
                  onCheckedChange={(on) =>
                    isEvent
                      ? onFiltersChange({
                          ...filters,
                          includeEvents: on,
                          entityTypes: on
                            ? withAll(filters.entityTypes, [type], true)
                            : filters.entityTypes,
                        })
                      : set("entityTypes", toggled(filters.entityTypes, type))
                  }
                  icon={meta.Icon}
                  iconColor={meta.color}
                  label={`${meta.label}s`}
                  count={counts.get(type)}
                />
                {type === "selector" && (
                  <SelectorTypeRows
                    counts={selectorCounts}
                    hidden={filters.hiddenSelectorTypes}
                    disabled={!checked}
                    onChange={(hidden) => set("hiddenSelectorTypes", hidden)}
                  />
                )}
              </Fragment>
            );
          })}
        </div>
        <div className="space-y-2.5 border-t border-border/60 pt-3">
          <ToggleRow
            control="switch"
            checked={filters.rollUp}
            onCheckedChange={(on) =>
              onFiltersChange({ ...filters, rollUp: on, unrolledIds: [] })
            }
            label="Consolidate selectors"
            infoFigure={<ConsolidateFigure />}
            info="Each email address, phone number or account with exactly one owner is drawn as that person or organization, so you see who talks to whom. Shared ones (a family or team mailbox) stay separate. Right-click a node and choose Show selectors to draw one owner's selectors on their own."
          />
          {filters.rollUp && filters.unrolledIds.length > 0 && (
            <div className="flex items-center justify-between gap-2 pl-1 text-[11px] text-muted-foreground">
              {filters.unrolledIds.length}{" "}
              {filters.unrolledIds.length === 1
                ? "node shows its selectors"
                : "nodes show their selectors"}
              <button
                type="button"
                onClick={() => set("unrolledIds", [])}
                className="font-medium text-primary hover:underline"
              >
                Consolidate all
              </button>
            </div>
          )}
          <ToggleRow
            control="switch"
            checked={filters.showAutomated}
            onCheckedChange={(on) => set("showAutomated", on)}
            label="Automated addresses"
            info="No-reply, info@, notifications@ and other addresses nobody owns. Hidden by default: they are usually newsletters."
          />
        </div>
        {props.hiddenCount > 0 && (
          <Button
            variant="outline"
            size="sm"
            onClick={props.onUnhideAll}
            className="h-7 w-full gap-1.5 text-xs"
          >
            <Eye size={12} /> Show {props.hiddenCount} hidden{" "}
            {props.hiddenCount === 1 ? "node" : "nodes"}
          </Button>
        )}
      </PanelSection>

      <PanelSection
        icon={Spline}
        label="Relationships"
        href="/docs/ontology#relationships"
        defaultOpen={false}
      >
        <SelectAll
          label="All relationships"
          allOn={filters.relationshipTypes.length === LAYER_TYPES.length}
          noneOn={filters.relationshipTypes.length === 0}
          onChange={(on) =>
            set("relationshipTypes", on ? [...LAYER_TYPES] : [])
          }
        />
        {RELATIONSHIP_LAYERS.map((layer) => {
          const shown = layer.types.filter((t) =>
            isShown(filters.relationshipTypes, t)
          );
          return (
            <div key={layer.id} className="space-y-1.5">
              <ToggleRow
                checked={shown.length === layer.types.length}
                indeterminate={
                  shown.length > 0 && shown.length < layer.types.length
                }
                onCheckedChange={(on) =>
                  set(
                    "relationshipTypes",
                    withAll<RelationshipType>(
                      filters.relationshipTypes,
                      layer.types,
                      on
                    )
                  )
                }
                icon={layer.icon}
                label={<span className="font-medium">{layer.label}</span>}
                info={
                  <RelationshipBullets types={layer.types} intro={layer.info} />
                }
              />
              <div className="space-y-1.5 pl-6">
                {layer.types.map((t) => (
                  <ToggleRow
                    key={t}
                    checked={isShown(filters.relationshipTypes, t)}
                    onCheckedChange={() =>
                      set(
                        "relationshipTypes",
                        toggled<RelationshipType>(filters.relationshipTypes, t)
                      )
                    }
                    label={humanize(t)}
                    count={relCounts.get(t)}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </PanelSection>

      <PanelSection
        icon={Paintbrush}
        label="Appearance"
        info="How nodes are coloured, sized and labelled. Changes nothing about what is shown."
      >
        <ChoiceRow
          label="Colour by"
          value={props.colorMode}
          options={COLOR_OPTIONS}
          onChange={props.onColorModeChange}
        />
        {props.colorMode === "community" && graph && (
          <CommunityLegend
            graph={graph}
            hiddenIds={props.hiddenIds}
            timeHiddenIds={props.timeHiddenIds}
            visibleTypes={filters.entityTypes}
          />
        )}
        <ChoiceRow
          label="Size by"
          value={props.sizeMode}
          options={SIZE_OPTIONS}
          onChange={props.onSizeModeChange}
        />
        <ChoiceRow
          label="Labels"
          value={props.labelsMode}
          options={LABEL_OPTIONS}
          onChange={props.onLabelsModeChange}
        />
        {props.labelsMode === "all" && (
          <ChoiceRow
            label="How many labels"
            info="Few: only the biggest nodes. Many: more labels, with more overlap."
            value={densityChoice(props.labelDensity)}
            options={DENSITY_OPTIONS}
            onChange={(v) => props.onLabelDensityChange(DENSITY_VALUES[v])}
          />
        )}
      </PanelSection>

      <PanelSection
        icon={LayoutGrid}
        label="Layout"
        info="How nodes are positioned on the canvas. Drag any node to move it yourself."
        defaultOpen={false}
      >
        <div className="space-y-1">
          {LAYOUT_KINDS.map((kind) => (
            <button
              key={kind}
              type="button"
              onClick={() => props.onLayoutChange(kind)}
              aria-pressed={props.layout === kind}
              className={
                props.layout === kind
                  ? "flex w-full flex-col rounded-md border border-primary/50 bg-primary/10 px-2.5 py-1.5 text-left"
                  : "flex w-full flex-col rounded-md border border-border px-2.5 py-1.5 text-left hover:bg-muted"
              }
            >
              <span className="text-xs font-medium text-foreground">
                {LAYOUT_LABELS[kind]}
              </span>
              <span className="text-[11px] text-muted-foreground">
                {LAYOUT_INFO[kind]}
              </span>
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={props.onRelayout}
            className="h-7 flex-1 gap-1.5 text-xs"
          >
            <RotateCw size={12} /> Arrange again
          </Button>
          <Button
            variant={props.liveLayout ? "default" : "outline"}
            size="sm"
            onClick={props.onToggleLiveLayout}
            className="h-7 flex-1 gap-1.5 text-xs"
          >
            <Play size={12} /> {props.liveLayout ? "Moving" : "Keep moving"}
          </Button>
        </div>
      </PanelSection>

      <MoreFilters filters={filters} onFiltersChange={onFiltersChange} />
    </div>
  );
}

function MoreFilters({
  filters,
  onFiltersChange,
}: {
  filters: GraphFilters;
  onFiltersChange: (next: GraphFilters) => void;
}) {
  const active =
    filters.minWeight > 1 ||
    filters.direction !== "both" ||
    !!filters.dateFrom ||
    !!filters.dateTo;

  return (
    <PanelSection
      icon={Filter}
      label="Filters"
      info="Keep only relationships in one direction, that happened often enough, or that were active in a date range."
      defaultOpen={active}
    >
      <ChoiceRow
        label="Direction from the starting points"
        info="Outgoing: relationships they originate (emails they sent). Incoming: ones pointing at them."
        value={filters.direction}
        options={DIRECTIONS}
        onChange={(direction) => onFiltersChange({ ...filters, direction })}
      />
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
          Weight at least
          <InfoHint text="Weight is how many times it happened: emails sent one way, calls, payments. 1 keeps everything. Relationships without a count (membership, family) always stay." />
        </span>
        <NumberStepper
          label="minimum weight"
          value={Math.max(1, filters.minWeight)}
          min={1}
          max={500}
          onCommit={(v) =>
            onFiltersChange({ ...filters, minWeight: v <= 1 ? 0 : v })
          }
        />
      </div>
      <div className="space-y-1.5">
        <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
          Happened between
          <InfoHint text="Emails, calls and payments carry the dates of the first and last time they happened; this keeps the ones that overlap the range. Relationships without dates (membership, family, an address belonging to someone) always stay. The Timeline button shows the same thing as a chart." />
        </span>
        <div className="grid grid-cols-2 gap-2">
          <DatePicker
            compact
            className="h-8"
            placeholder="From"
            value={filters.dateFrom}
            onChange={(dateFrom) => onFiltersChange({ ...filters, dateFrom })}
          />
          <DatePicker
            compact
            className="h-8"
            placeholder="To"
            value={filters.dateTo}
            onChange={(iso) =>
              onFiltersChange({
                ...filters,
                // the picked day is inclusive
                dateTo:
                  iso && new Date(Date.parse(iso) + 86_399_999).toISOString(),
              })
            }
          />
        </div>
      </div>
      {active && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            onFiltersChange({
              ...filters,
              minWeight: EMPTY_GRAPH_FILTERS.minWeight,
              direction: EMPTY_GRAPH_FILTERS.direction,
              dateFrom: undefined,
              dateTo: undefined,
            })
          }
          className="h-7 w-full gap-1.5 text-xs text-muted-foreground"
        >
          <X size={12} /> Clear filters
        </Button>
      )}
    </PanelSection>
  );
}
