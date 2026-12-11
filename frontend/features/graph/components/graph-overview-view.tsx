"use client";

import { EmptyState } from "@/components/empty-state";
import { PageError, PageLoading } from "@/components/page-loading";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useDataset } from "@/features/datasets/api";
import { EdgeInspector } from "@/features/graph/components/edge-inspector";
import { GRAPH_NODE_TYPE_META } from "@/features/entities/components/entity-type-meta";
import {
  GRAPH_NODE_TYPES,
  type GraphNodeType,
  type SelectorType,
} from "@/features/entities/types";
import {
  COLOR_OPTIONS,
  LABEL_OPTIONS,
  SIZE_OPTIONS,
} from "@/features/graph/components/explore-display-panel";
import { ComputeStatus } from "@/features/graph/components/compute-status";
import {
  ChoiceRow,
  DragHandle,
  GraphSidePanel,
  InfoHint,
  LoadingRing,
  PanelSection,
  SelectAll,
  ToggleRow,
  ToolButton,
} from "@/features/graph/components/graph-controls";
import type {
  EdgePick,
  LabelsMode,
} from "@/features/graph/components/network-canvas";
import {
  SaveGroupDialog,
  type SaveGroupTarget,
} from "@/features/graph/components/save-group-dialog";
import { Button } from "@/components/ui/button";
import {
  CreateRelationshipDialog,
  type RelationshipEnds,
} from "@/features/graph/components/create-relationship-dialog";
import {
  CohesionFigure,
  CopiedTogetherFigure,
  InterLinksFigure,
  IntraTiesFigure,
} from "@/features/graph/components/info-figures";
import { RelationshipsTable } from "@/features/graph/components/relationships-table";
import { OverviewTable } from "@/features/graph/components/overview-table";
import {
  explainCommunity,
  nodeAffinity,
  percent,
} from "@/features/graph/lib/community-explain";
import { OverviewNodeInspector } from "@/features/graph/components/overview-node-inspector";
import { useGraphOverview } from "@/features/graph/hooks/use-graph-overview";
import type {
  ColorMode,
  SizeMode,
} from "@/features/graph/hooks/use-graph-explore";
import {
  OUTLIER_SCORE,
  communityColor,
  communityOfNodeId,
} from "@/features/graph/lib/build-overview-network";
import type {
  CommunitySummary,
  GraphOverview,
  OverviewNode,
} from "@/features/graph/types";
import { cn } from "@/lib/utils";
import {
  ArrowLeft,
  BookOpen,
  CircleDot,
  Loader2,
  Maximize2,
  Network,
  Paintbrush,
  PanelBottom,
  PanelBottomClose,
  SlidersHorizontal,
  Sparkles,
  Spline,
  Table2,
  UsersRound,
} from "lucide-react";
import dynamic from "next/dynamic";
import { Fragment, useRef, useState } from "react";
import { SelectorTypeRows } from "@/features/graph/components/selector-type-rows";
import { guessSelectorType } from "@/features/graph/lib/node-glyphs";

const NetworkCanvas = dynamic(
  () =>
    import("@/features/graph/components/network-canvas").then(
      (m) => m.NetworkCanvas
    ),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full items-center justify-center rounded-xl border border-border bg-background text-xs text-muted-foreground">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading canvas…
      </div>
    ),
  }
);

const EMPTY = new Set<string>();
/** share of the map + table area the table takes */
const TABLE_SHARE = { min: 0.15, initial: 0.5, max: 0.85 };
type TableMode = "split" | "max" | "hidden";

type Focus = { kind: "outliers" } | null;

interface ViewOptions {
  includePeripheral: boolean;
  colorMode: ColorMode;
  sizeMode: SizeMode;
  labelsMode: LabelsMode;
  /** the kinds of node drawn (empty = none) */
  visibleTypes: GraphNodeType[];
  /** selector types hidden on the canvas (email, phone, ...) */
  hiddenSelectorTypes: SelectorType[];
}

function DatasetName({ id }: { id: string }) {
  const { data } = useDataset(id);
  return <>{data?.name ?? "…"}</>;
}

function CommunityExplain({
  overview,
  community,
  onSelect,
  onOpen,
}: {
  overview: GraphOverview;
  community: number;
  onSelect: (id: string) => void;
  onOpen: (community: number) => void;
}) {
  const why = explainCommunity(overview, community);
  const name = (node: OverviewNode) => (
    <button
      type="button"
      onClick={() => onSelect(node.id)}
      className="truncate text-foreground hover:text-primary"
    >
      {node.displayName}
    </button>
  );
  const chip = (c: number) => (
    <button
      type="button"
      onClick={() => onOpen(c)}
      className="inline-flex items-center gap-1 text-annotation hover:underline"
    >
      <span
        className="size-1.5 rounded-full"
        style={{ background: communityColor(c) }}
      />
      {c}
    </button>
  );
  return (
    <div className="space-y-2.5 rounded-lg border border-annotation/30 bg-annotation/5 p-2 text-[11px] text-muted-foreground">
      <p>
        <span className="font-semibold text-foreground">
          {percent(why.cohesion)}
        </span>{" "}
        of its members&apos; email stays inside the community (
        {Math.round(why.internal).toLocaleString()} inside,{" "}
        {Math.round(why.external).toLocaleString()} out).{" "}
        <InfoHint
          className="inline-flex align-middle"
          figure={<CohesionFigure />}
          text="Cohesion: of all the email its members send and receive, the share that is with other members. High means a tight group that mostly talks among itself."
        />
      </p>
      {why.ties.length > 0 && (
        <div>
          <p className="mb-1 flex items-center gap-1 font-medium text-foreground">
            Intra-community ties
            <InfoHint
              figure={<IntraTiesFigure />}
              text="Ties within this community: the pairs of members who email each other the most (both ways added up). Usually the core of the group."
            />
          </p>
          <ul className="space-y-0.5">
            {why.ties.map((tie) => (
              <li
                key={`${tie.a.id}|${tie.b.id}`}
                className="flex items-center gap-1"
              >
                <span className="flex min-w-0 flex-1 items-center gap-1">
                  {name(tie.a)} <span className="shrink-0">↔</span>{" "}
                  {name(tie.b)}
                </span>
                <span className="shrink-0 tabular-nums">
                  {tie.weight.toLocaleString()}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {why.bridges.length > 0 && (
        <div>
          <p className="mb-1 flex items-center gap-1 font-medium text-foreground">
            Inter-community links
            <InfoHint
              figure={<InterLinksFigure />}
              text="Links between communities: the members who email people in other communities the most, and (the dots) which communities they reach. They are how this group connects to the rest."
            />
          </p>
          <ul className="space-y-0.5">
            {why.bridges.map((bridge) => (
              <li key={bridge.node.id} className="flex items-center gap-1">
                <span className="min-w-0 flex-1 truncate">
                  {name(bridge.node)}
                </span>
                <span className="flex shrink-0 gap-1.5">
                  {bridge.to.map((t) => (
                    <span key={t.community}>{chip(t.community)}</span>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {why.neighbours.length > 0 && (
        <p className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium text-foreground">
            Closest communities
          </span>
          {why.neighbours.map((n) => (
            <span key={n.community}>{chip(n.community)}</span>
          ))}
        </p>
      )}
    </div>
  );
}

function CommunityList({
  overview,
  communities,
  open,
  loaded,
  onOpen,
  onSave,
  onSelect,
}: {
  overview: GraphOverview;
  communities: CommunitySummary[];
  /** the community whose members are drawn, if any */
  open: number | null;
  /** its members have arrived */
  loaded: boolean;
  onOpen: (community: number | null) => void;
  onSave: (community: CommunitySummary) => void;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className="flex flex-col gap-0.5 p-1.5">
      <li className="flex items-center gap-1 px-2 pb-1 text-[11px] text-muted-foreground">
        Groups that mostly email each other.
        <InfoHint
          figure={<CopiedTogetherFigure />}
          text="Model output (Leiden community detection) over who emails whom and who is copied on the same emails, recomputed every time graph-analytics runs, so membership can shift unless you save a group. Click one to open it and draw its members. Each is named after its most central members."
        />
      </li>
      {communities.map((c) => {
        const active = open === c.community;
        return (
          <li key={c.community}>
            <button
              type="button"
              onClick={() => onOpen(active ? null : c.community)}
              className={cn(
                "flex w-full flex-col gap-0.5 rounded-lg px-2 py-1.5 text-left hover:bg-muted/50",
                active && "bg-annotation/10"
              )}
            >
              <span className="flex items-center gap-1.5 text-xs font-medium text-foreground">
                <span
                  className="size-2 shrink-0 rounded-full"
                  style={{ background: communityColor(c.community) }}
                />
                {c.coreSize.toLocaleString()}{" "}
                {c.coreSize === 1 ? "member" : "members"}
                {c.size > c.coreSize && (
                  <span className="font-normal text-muted-foreground">
                    + {(c.size - c.coreSize).toLocaleString()} one-contact
                  </span>
                )}
              </span>
              <span className="truncate text-[11px] text-muted-foreground">
                {c.topMembers.join(", ")}
              </span>
            </button>
            {active && loaded && (
              <div className="space-y-2 px-2 pb-1.5 pt-0.5">
                <CommunityExplain
                  overview={overview}
                  community={c.community}
                  onSelect={onSelect}
                  onOpen={onOpen}
                />
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onSave(c)}
                  className="h-7 w-full gap-1.5 text-xs"
                >
                  <UsersRound size={12} /> Save as group
                </Button>
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function OutlierList({
  nodes,
  onSelect,
}: {
  nodes: OverviewNode[];
  onSelect: (id: string) => void;
}) {
  const ranked = nodes.toSorted(
    (a, b) => b.metrics.anomalyScore - a.metrics.anomalyScore
  );
  return (
    <ul className="flex flex-col gap-0.5 p-1.5">
      <li className="flex items-center gap-1 px-2 pb-1 text-[11px] text-muted-foreground">
        Outliers: nodes that behave least like the rest.
        <InfoHint text="Model output (isolation forest over sending, receiving, bridging and how tight-knit each node's contacts are). A lead to look at, not a finding. Click one to open its community; it is ringed in amber on the canvas." />
      </li>
      {ranked.map((n) => (
        <li key={n.id}>
          <button
            type="button"
            onClick={() => onSelect(n.id)}
            className="flex w-full flex-col gap-0.5 rounded-lg px-2 py-1.5 text-left hover:bg-muted/50"
          >
            <span className="flex items-center justify-between gap-2 text-xs font-medium text-foreground">
              <span className="truncate">{n.displayName}</span>
              <span className="shrink-0 tabular-nums text-annotation">
                {n.metrics.anomalyScore.toFixed(2)}
              </span>
            </span>
            <span className="truncate text-[11px] text-muted-foreground">
              {n.metrics.anomalyReasons.join(" · ")}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function OverviewDisplay({
  options,
  onChange,
  overview,
}: {
  options: ViewOptions;
  onChange: (next: ViewOptions) => void;
  overview: GraphOverview;
}) {
  const set = <K extends keyof ViewOptions>(key: K, value: ViewOptions[K]) =>
    onChange({ ...options, [key]: value });
  const counts = new Map<string, number>();
  for (const n of overview.nodes)
    counts.set(n.entityType, (counts.get(n.entityType) ?? 0) + 1);
  const present = GRAPH_NODE_TYPES.filter((t) => counts.has(t));
  const selectorCounts = new Map<SelectorType, number>();
  for (const n of overview.nodes) {
    const type =
      n.entityType === "selector"
        ? (n.selectorType ?? guessSelectorType(n.displayName))
        : null;
    if (type) selectorCounts.set(type, (selectorCounts.get(type) ?? 0) + 1);
  }
  const shown = (t: GraphNodeType) => options.visibleTypes.includes(t);
  const toggle = (t: GraphNodeType) =>
    set(
      "visibleTypes",
      shown(t)
        ? options.visibleTypes.filter((v) => v !== t)
        : [...options.visibleTypes, t]
    );
  const keyRows = [
    {
      swatch: <span className="size-2.5 rounded-full ring-2 ring-annotation" />,
      label: "Amber ring: outlier (see the Outliers tab)",
    },
    {
      swatch: <span className="size-2.5 rounded-full bg-muted-foreground/40" />,
      label: "Small grey node: in another community, linked to this one",
    },
    {
      swatch: <span className="h-0.5 w-3 bg-muted-foreground" />,
      label: "Thicker line: more emails between the two",
    },
  ];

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
            present.every(shown) && options.hiddenSelectorTypes.length === 0
          }
          noneOn={!present.some(shown)}
          onChange={(on) =>
            onChange({
              ...options,
              visibleTypes: on ? [...GRAPH_NODE_TYPES] : [],
              hiddenSelectorTypes: on ? [] : options.hiddenSelectorTypes,
            })
          }
        />
        <div className="space-y-2">
          {present.map((type) => {
            const meta = GRAPH_NODE_TYPE_META[type];
            return (
              <Fragment key={type}>
                <ToggleRow
                  checked={shown(type)}
                  onCheckedChange={() => toggle(type)}
                  icon={meta.Icon}
                  iconColor={meta.color}
                  label={`${meta.label}s`}
                  count={counts.get(type)}
                />
                {type === "selector" && (
                  <SelectorTypeRows
                    counts={selectorCounts}
                    hidden={options.hiddenSelectorTypes}
                    disabled={!shown(type)}
                    onChange={(hidden) => set("hiddenSelectorTypes", hidden)}
                  />
                )}
              </Fragment>
            );
          })}
        </div>
        <div className="border-t border-border/60 pt-3">
          <ToggleRow
            control="switch"
            checked={options.includePeripheral}
            onCheckedChange={(on) => set("includePeripheral", on)}
            label="Addresses with only one contact"
            info="Addresses that only ever emailed one other address: mostly newsletters and one-off senders. Hidden by default because in a mailbox they are most of the graph."
          />
        </div>
      </PanelSection>
      <PanelSection
        icon={Paintbrush}
        label="Appearance"
        info="How nodes are coloured, sized and labelled. Changes nothing about what is shown."
      >
        <ChoiceRow
          label="Colour by"
          info="Community colours are the groups listed in the Communities tab."
          value={options.colorMode}
          options={COLOR_OPTIONS}
          onChange={(v) => set("colorMode", v)}
        />
        <ChoiceRow
          label="Size by"
          value={options.sizeMode}
          options={SIZE_OPTIONS}
          onChange={(v) => set("sizeMode", v)}
        />
        <ChoiceRow
          label="Labels"
          value={options.labelsMode}
          options={LABEL_OPTIONS}
          onChange={(v) => set("labelsMode", v)}
        />
      </PanelSection>
      <PanelSection
        icon={BookOpen}
        label="Reading the graph"
        info="What the marks on the canvas mean."
        defaultOpen={false}
      >
        <div className="space-y-2 text-xs">
          {keyRows.map((row) => (
            <div key={row.label} className="flex items-center gap-2">
              <span className="flex w-3 justify-center">{row.swatch}</span>
              {row.label}
            </div>
          ))}
          {overview.dateComputed && (
            <p className="text-[11px] text-muted-foreground">
              Computed {new Date(overview.dateComputed).toLocaleString()} by
              graph-analytics.
            </p>
          )}
        </div>
      </PanelSection>
    </div>
  );
}

interface GraphOverviewViewProps {
  datasetIds: string[];
  /** open the explore view seeded with this node */
  onExplore: (id: string) => void;
  /** open the explore view seeded with several nodes */
  onExploreMany: (ids: string[]) => void;
}

/**
 * The whole dataset at once, drawn from what `cipher graph-analytics` stored: positions,
 * Leiden communities, PageRank and outlier scores. Communities and outliers are model
 * output, so they use the annotation colour.
 */
export function GraphOverviewView({
  datasetIds,
  onExplore,
  onExploreMany,
}: GraphOverviewViewProps) {
  const [pickedId, setPickedId] = useState<string | null>(null);
  const datasetId =
    pickedId && datasetIds.includes(pickedId) ? pickedId : datasetIds[0];
  const [options, setOptions] = useState<ViewOptions>({
    includePeripheral: false,
    colorMode: "community",
    sizeMode: "importance",
    labelsMode: "all",
    visibleTypes: [...GRAPH_NODE_TYPES],
    hiddenSelectorTypes: [],
  });
  const [focus, setFocus] = useState<Focus>(null);
  const [openCommunity, setOpenCommunity] = useState<number | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<EdgePick | null>(null);
  const [panelTab, setPanelTab] = useState("communities");
  const [panelCollapsed, setPanelCollapsed] = useState(false);
  const [saveTarget, setSaveTarget] = useState<SaveGroupTarget | null>(null);
  const [connectEnds, setConnectEnds] = useState<RelationshipEnds | null>(null);
  const [tableShare, setTableShare] = useState(TABLE_SHARE.initial);
  const splitRef = useRef<HTMLDivElement>(null);
  const [tableMode, setTableMode] = useState<TableMode>("split");
  const [tableView, setTableView] = useState<"nodes" | "relationships">(
    "nodes"
  );
  const dragFrom = useRef({ share: TABLE_SHARE.initial, height: 1 });

  const { data, isPending, isError, isFetching, refetch } = useGraphOverview(
    datasetId
      ? {
          datasetId,
          includePeripheral: options.includePeripheral,
          ...(openCommunity === null ? {} : { community: openCommunity }),
        }
      : null
  );
  const overview = data?.overview;
  const built = data?.built;

  // with `keepPreviousData` the last community stays drawn until the next one arrives
  const loadedCommunity =
    openCommunity !== null &&
    overview?.nodes.some(
      (n) => !n.isOutside && n.metrics.community === openCommunity
    )
      ? openCommunity
      : null;
  const nodesById = new Map(overview?.nodes.map((n) => [n.id, n]));
  const members = (overview?.nodes ?? []).filter((n) => !n.isOutside);
  const importanceRank = new Map(
    members
      .toSorted((a, b) => b.metrics.pagerank - a.metrics.pagerank)
      .map((n, i) => [n.id, i + 1])
  );
  const outlierIds = new Set(
    members
      .filter((n) => n.metrics.anomalyScore >= OUTLIER_SCORE)
      .map((n) => n.id)
  );
  const highlightIds = focus?.kind === "outliers" ? outlierIds : EMPTY;
  const communities = (overview?.communities ?? []).filter(
    (c) => c.coreSize > 0
  );
  const selected = selectedId ? nodesById.get(selectedId) : undefined;
  const select = (id: string | null) => {
    setSelectedEdge(null);
    setSelectedId(id);
  };
  const open = (community: number | null) => {
    setOpenCommunity(community);
    setFocus(null);
    select(null);
  };
  const openCommunitySummary = communities.find(
    (c) => c.community === openCommunity
  );

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex h-full flex-col gap-3">
        <div className="flex shrink-0 flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-2">
          {datasetIds.length > 1 && (
            <Select
              value={datasetId}
              onValueChange={(id) => {
                setPickedId(id);
                open(null);
              }}
            >
              <SelectTrigger className="h-8 w-48 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {datasetIds.map((id) => (
                  <SelectItem key={id} value={id} className="text-xs">
                    <DatasetName id={id} />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          {loadedCommunity !== null && (
            <ToolButton
              icon={Sparkles}
              label={`Highlight outliers · ${outlierIds.size.toLocaleString()}`}
              annotation
              active={focus?.kind === "outliers"}
              onClick={() =>
                setFocus(
                  focus?.kind === "outliers" ? null : { kind: "outliers" }
                )
              }
              info="Highlight this community's outliers: nodes that behave least like the rest (model output). The Outliers tab lists the dataset's strongest ones with reasons."
            />
          )}
          <span className="ml-auto flex items-center gap-1.5 pr-1 text-[11px] text-muted-foreground">
            {overview?.dateComputed &&
              (loadedCommunity === null
                ? `${communities.length.toLocaleString()} communities`
                : overview.memberCount > members.length
                  ? `${members.length.toLocaleString()} most important of ${overview.memberCount.toLocaleString()} members · ${overview.edges.length.toLocaleString()} edges`
                  : `${members.length.toLocaleString()} members · ${overview.edges.length.toLocaleString()} edges`)}
          </span>
          {overview?.dateComputed && <ComputeStatus overview={overview} />}
        </div>

        <div className="flex min-h-0 flex-1 gap-3">
          {overview?.dateComputed && (
            <GraphSidePanel
              active={panelTab}
              onActiveChange={setPanelTab}
              collapsed={panelCollapsed}
              onCollapsedChange={setPanelCollapsed}
              tabs={[
                {
                  id: "display",
                  label: "Display",
                  icon: SlidersHorizontal,
                  content: (
                    <OverviewDisplay
                      options={options}
                      onChange={setOptions}
                      overview={overview}
                    />
                  ),
                },
                {
                  id: "communities",
                  label: "Communities",
                  icon: Network,
                  annotation: true,
                  content: (
                    <CommunityList
                      overview={overview}
                      onSelect={select}
                      communities={communities}
                      open={openCommunity}
                      loaded={loadedCommunity !== null}
                      onOpen={open}
                      onSave={(c) =>
                        datasetId &&
                        setSaveTarget({
                          datasetId,
                          defaultName: c.topMembers.slice(0, 2).join(" and "),
                          sourceLabel:
                            "this community (those drawn on the canvas)",
                          evidence: "saved_community",
                          personIds: members
                            .filter(
                              (n) =>
                                n.metrics.community === c.community &&
                                n.entityType === "person"
                            )
                            .map((n) => n.id),
                        })
                      }
                    />
                  ),
                },
                {
                  id: "outliers",
                  label: "Outliers",
                  icon: Sparkles,
                  annotation: true,
                  content: (
                    <OutlierList
                      nodes={overview.outliers}
                      onSelect={(id) => {
                        const node = overview.outliers.find((n) => n.id === id);
                        if (node && node.metrics.community !== openCommunity)
                          open(node.metrics.community);
                        select(id);
                      }}
                    />
                  ),
                },
              ]}
            />
          )}

          <div className="relative z-0 min-w-0 flex-1">
            {!datasetId ? (
              <EmptyState
                icon={Network}
                title="Choose a dataset"
                body="Pick a dataset in the top bar to see its whole graph."
              />
            ) : isError ? (
              <PageError
                title="Couldn’t load the graph"
                body="Loading the stored graph failed. Try again."
                onRetry={() => refetch()}
              />
            ) : isPending || !overview || !built ? (
              <PageLoading icon={Network} label="Loading graph…" />
            ) : !overview.dateComputed ? (
              <EmptyState
                icon={Network}
                title="Not computed yet"
                body={`Run “cipher graph-analytics --dataset-id ${datasetId}” after relationships and entity resolution to compute this dataset’s communities, layout and outliers.`}
              />
            ) : (
              <div ref={splitRef} className="flex h-full flex-col">
                <div
                  className={cn(
                    "relative min-h-0 flex-1",
                    tableMode === "max" && "hidden"
                  )}
                >
                  <NetworkCanvas
                    built={built}
                    hiddenIds={EMPTY}
                    timeHiddenIds={EMPTY}
                    timeWindow={null}
                    multiIds={EMPTY}
                    visibleTypes={options.visibleTypes}
                    hiddenSelectorTypes={options.hiddenSelectorTypes}
                    visibleRelTypes={[]}
                    labelsMode={options.labelsMode}
                    labelDensity={1}
                    colorMode={options.colorMode}
                    sizeMode={options.sizeMode}
                    liveLayout={false}
                    selectedId={selectedId}
                    selectedEdgeId={selectedEdge?.id ?? null}
                    highlightIds={highlightIds}
                    pathIds={[]}
                    pathAnchors={[]}
                    exportNonce={0}
                    onSelect={(id) => {
                      const community = id ? communityOfNodeId(id) : null;
                      if (community === null) select(id);
                      else open(community);
                    }}
                    onToggleMulti={() => {}}
                    onSelectEdge={(e) => {
                      if (e) setSelectedId(null);
                      setSelectedEdge(e);
                    }}
                    onNodeContextMenu={() => {}}
                    onDragEnd={() => {}}
                    onExpand={onExplore}
                    controls="communities"
                  />
                  <LoadingRing active={isFetching} label="Updating graph" />
                  {openCommunity !== null && (
                    <button
                      type="button"
                      onClick={() => open(null)}
                      className="absolute left-3 top-3 z-10 flex items-center gap-1 rounded-md border border-annotation/40 bg-card px-2 py-1 text-[11px] text-annotation"
                    >
                      <ArrowLeft size={11} /> All communities
                      {openCommunitySummary && (
                        <span className="text-muted-foreground">
                          · showing {openCommunitySummary.topMembers[0]}&apos;s
                          community
                        </span>
                      )}
                    </button>
                  )}
                  {openCommunity === null && (
                    <p className="pointer-events-none absolute left-3 top-3 z-10 rounded-md border border-border bg-card/90 px-2 py-1 text-[11px] text-muted-foreground">
                      Each bubble is a community. Click one to open it.
                    </p>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-2 py-1">
                  <div className="flex rounded-md border border-border p-0.5">
                    {(
                      [
                        { value: "nodes", label: "Nodes", icon: Table2 },
                        {
                          value: "relationships",
                          label: "Relationships",
                          icon: Spline,
                        },
                      ] as const
                    ).map((option) => (
                      <button
                        key={option.value}
                        type="button"
                        aria-pressed={tableView === option.value}
                        onClick={() => {
                          setTableView(option.value);
                          if (tableMode === "hidden") setTableMode("split");
                        }}
                        className={cn(
                          "flex h-6 items-center gap-1.5 rounded px-2 text-xs font-medium",
                          tableView === option.value
                            ? "bg-muted text-foreground"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <option.icon size={12} /> {option.label}
                      </button>
                    ))}
                  </div>
                  <div className="flex-1">
                    {tableMode === "split" && (
                      <DragHandle
                        orientation="horizontal"
                        label="Drag to resize the map and the table"
                        onDragStart={() => {
                          dragFrom.current = {
                            share: tableShare,
                            height: splitRef.current?.clientHeight || 1,
                          };
                        }}
                        onDrag={(delta) =>
                          setTableShare(
                            Math.min(
                              TABLE_SHARE.max,
                              Math.max(
                                TABLE_SHARE.min,
                                dragFrom.current.share -
                                  delta / dragFrom.current.height
                              )
                            )
                          )
                        }
                      />
                    )}
                  </div>
                  {(
                    [
                      {
                        mode: "hidden",
                        label: "Map only",
                        icon: PanelBottomClose,
                      },
                      {
                        mode: "split",
                        label: "Map and table",
                        icon: PanelBottom,
                      },
                      { mode: "max", label: "Table only", icon: Maximize2 },
                    ] as const
                  ).map((option) => (
                    <button
                      key={option.mode}
                      type="button"
                      title={option.label}
                      aria-label={option.label}
                      aria-pressed={tableMode === option.mode}
                      onClick={() => setTableMode(option.mode)}
                      className={cn(
                        "flex size-7 items-center justify-center rounded-md",
                        tableMode === option.mode
                          ? "bg-muted text-foreground"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground"
                      )}
                    >
                      <option.icon size={14} />
                    </button>
                  ))}
                </div>
                {tableMode !== "hidden" && (
                  <div
                    style={
                      tableMode === "split"
                        ? { height: `${tableShare * 100}%` }
                        : undefined
                    }
                    className={cn(
                      "min-h-0",
                      tableMode === "split" ? "shrink-0" : "flex-1"
                    )}
                  >
                    {tableView === "relationships" && datasetId ? (
                      <RelationshipsTable
                        datasetId={datasetId}
                        entityIds={
                          focus?.kind === "outliers"
                            ? [...outlierIds]
                            : members.map((n) => n.id)
                        }
                        scopeLabel={
                          focus?.kind === "outliers"
                            ? "the outliers"
                            : loadedCommunity !== null
                              ? "this community"
                              : "this dataset"
                        }
                        selected={
                          selected
                            ? { id: selected.id, name: selected.displayName }
                            : null
                        }
                        onSelect={select}
                      />
                    ) : loadedCommunity === null ? (
                      <EmptyState
                        icon={Table2}
                        title="Open a community"
                        body="Pick a community on the map or in the Communities tab to list its members here."
                      />
                    ) : (
                      <OverviewTable
                        nodes={
                          focus?.kind === "outliers"
                            ? members.filter((n) => outlierIds.has(n.id))
                            : members
                        }
                        importanceRank={importanceRank}
                        selectedId={selectedId}
                        onSelect={select}
                        onExplore={onExploreMany}
                        onConnect={(srcId, dstId) =>
                          setConnectEnds({ srcId, dstId })
                        }
                        onSaveGroup={(ids) =>
                          datasetId &&
                          setSaveTarget({
                            datasetId,
                            defaultName: "",
                            sourceLabel: "your selection",
                            evidence: "analyst_set",
                            personIds: ids,
                          })
                        }
                      />
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {selected && (
            <OverviewNodeInspector
              key={selected.id}
              node={selected}
              community={overview?.communities.find(
                (c) => c.community === selected.metrics.community
              )}
              importanceRank={importanceRank.get(selected.id) ?? 0}
              nodeCount={members.length}
              onClose={() => setSelectedId(null)}
              onFocusCommunity={open}
              onExplore={onExplore}
              affinity={overview ? nodeAffinity(overview, selected.id) : []}
              datasetIds={datasetId ? [datasetId] : []}
            />
          )}
          {!selected && selectedEdge && (
            <EdgeInspector
              key={selectedEdge.id}
              edge={selectedEdge}
              onClose={() => setSelectedEdge(null)}
            />
          )}
        </div>
      </div>
      <CreateRelationshipDialog
        ends={connectEnds}
        datasetIds={datasetId ? [datasetId] : []}
        onClose={() => setConnectEnds(null)}
      />
      <SaveGroupDialog
        target={saveTarget}
        onClose={() => setSaveTarget(null)}
      />
    </TooltipProvider>
  );
}
