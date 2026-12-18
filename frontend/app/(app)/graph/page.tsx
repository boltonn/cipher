"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { PageError } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { DatasetSelect } from "@/features/datasets/components/dataset-select";
import { useDatasetScope } from "@/features/datasets/hooks/use-selected-datasets";
import { EdgeInspector } from "@/features/graph/components/edge-inspector";
import { useRestrictedEvidence } from "@/features/entities/hooks/use-restricted-evidence";
import {
  CreateRelationshipDialog,
  type RelationshipEnds,
} from "@/features/graph/components/create-relationship-dialog";
import { SaveGroupDialog, type SaveGroupTarget } from "@/features/graph/components/save-group-dialog";
import { EntityBrowseDialog } from "@/features/graph/components/entity-browse-dialog";
import { EventNodeInspector } from "@/features/graph/components/event-node-inspector";
import { GraphContextMenu, type ContextTarget } from "@/features/graph/components/graph-context-menu";
import { ExploreDisplayPanel } from "@/features/graph/components/explore-display-panel";
import { GraphSidePanel, LoadingRing } from "@/features/graph/components/graph-controls";
import { GraphOverviewView } from "@/features/graph/components/graph-overview-view";
import { GraphSelectionBar } from "@/features/graph/components/graph-selection-bar";
import { GraphTimeBar } from "@/features/graph/components/graph-time-bar";
import { GraphToolbar } from "@/features/graph/components/graph-toolbar";
import type { EdgePick, LabelsMode } from "@/features/graph/components/network-canvas";
import { NodeInspector } from "@/features/graph/components/node-inspector";
import { useGraphExplore } from "@/features/graph/hooks/use-graph-explore";
import { useGraphOverview } from "@/features/graph/hooks/use-graph-overview";
import type { GraphOverview } from "@/features/graph/types";
import { cn } from "@/lib/utils";
import {
  Compass,
  Database,
  Loader2,
  Network,
  Route,
  Share2,
  Target,
  SlidersHorizontal,
  Table2,
  Waypoints,
  X,
} from "lucide-react";
import { entitiesService } from "@/features/entities/api";
import { useQueries } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";
import { useEffect, useRef, useState } from "react";
import { entityLabel } from "@/features/entities/lib/entity-label";

// sigma is browser-only (reads WebGL globals at module scope).
const NetworkCanvas = dynamic(() => import("@/features/graph/components/network-canvas").then((m) => m.NetworkCanvas), {
  ssr: false,
  loading: () => (
    <div className="flex h-full items-center justify-center rounded-xl border border-border bg-background text-xs text-muted-foreground">
      <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading canvas…
    </div>
  ),
});

type GraphView = "explore" | "overview";

const VIEWS: {
  value: GraphView;
  label: string;
  icon: typeof Compass;
  info: string;
}[] = [
  {
    value: "explore",
    label: "Seeds",
    icon: Target,
    info: "Start from the people, organizations or addresses you pick (the seeds), see who they're connected to, and double-click any node to pull in more. Best for following one person or question.",
  },
  {
    value: "overview",
    label: "Communities",
    icon: Network,
    info: "Community detection over the whole dataset: every connected person and address at once, grouped into communities by graph-analytics, with the most important ones and the outliers marked. Best for getting the lay of the land.",
  },
];

const STARTING_POINTS = 8;

function StartingPoints({
  overview,
  onPick,
  onBrowse,
  onOpenOverview,
}: {
  overview: GraphOverview | undefined;
  onPick: (id: string) => void;
  onBrowse: () => void;
  onOpenOverview: () => void;
}) {
  const top = (overview?.nodes ?? [])
    .filter((n) => n.entityType === "person" || n.entityType === "organization")
    .toSorted((a, b) => b.metrics.pagerank - a.metrics.pagerank)
    .slice(0, STARTING_POINTS);
  return (
    <div className="flex h-full flex-col items-center justify-center gap-4 rounded-xl border border-dashed border-border/60 bg-muted/10 p-8 text-center">
      <Share2 className="size-6 text-muted-foreground/50" />
      <div>
        <p className="text-sm font-medium text-foreground">Pick where to start</p>
        <p className="mt-1 max-w-md text-xs text-muted-foreground">
          Search above for a person, organization or address, browse the entities table, or start from one of the most
          important people below. Double-click any node to pull in its connections.
        </p>
      </div>
      <Button variant="outline" size="sm" className="h-8 gap-1.5 text-xs" onClick={onBrowse}>
        <Table2 size={13} /> Browse entities
      </Button>
      {top.length > 0 && (
        <div className="flex max-w-xl flex-wrap justify-center gap-1.5">
          {top.map((n) => (
            <Button key={n.id} variant="outline" size="sm" className="h-7 text-xs" onClick={() => onPick(n.id)}>
              {entityLabel(n.displayName)}
            </Button>
          ))}
        </div>
      )}
      {overview?.dateComputed && (
        <Button variant="ghost" size="sm" className="gap-1.5 text-xs" onClick={onOpenOverview}>
          <Network size={13} /> See its communities instead
        </Button>
      )}
    </div>
  );
}

export default function GraphPage({ searchParams }: { searchParams: PageSearchParams }) {
  // ?seed=<id,id> deep link: merged into the stored seeds once (localStorage, so an effect).
  const linkedSeeds = usePageSearchParams(searchParams).get("seed");
  const processed = useRef(false);

  const { datasetIds, setDatasetIds } = useDatasetScope();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<EdgePick | null>(null);
  const [contextTarget, setContextTarget] = useState<ContextTarget | null>(null);
  const [labelsMode, setLabelsMode] = useState<LabelsMode>("all");
  const [labelDensity, setLabelDensity] = useState(0.6);
  const [liveLayout, setLiveLayout] = useState(false);
  const [exportNonce, setExportNonce] = useState(0);
  const [timeBarOpen, setTimeBarOpen] = useState(false);
  const [multiIds, setMultiIds] = useState<string[]>([]);
  const [chosenView, setChosenView] = useState<GraphView | null>(null);
  const [panelCollapsed, setPanelCollapsed] = useState(false);
  const [browseOpen, setBrowseOpen] = useState(false);
  const [saveTarget, setSaveTarget] = useState<SaveGroupTarget | null>(null);
  const [connectEnds, setConnectEnds] = useState<RelationshipEnds | null>(null);

  const explore = useGraphExplore(datasetIds);
  const { addSeeds } = explore;
  const { data: overviewData } = useGraphOverview(
    datasetIds[0] ? { datasetId: datasetIds[0], includePeripheral: false } : null
  );
  const overview = overviewData?.overview;
  // Nothing picked yet: open on the whole dataset when it has been computed.
  const view: GraphView =
    chosenView ?? (explore.seedIds.length === 0 && overview?.dateComputed ? "overview" : "explore");

  useEffect(() => {
    if (processed.current) return;
    const qsSeeds = linkedSeeds?.split(",").filter(Boolean);
    if (qsSeeds?.length) addSeeds(qsSeeds);
    processed.current = true;
  }, [linkedSeeds, addSeeds]);

  const graph = explore.built?.graph;
  // Names come from the entities themselves, so a chip never waits on the graph fetch.
  const seedEntities = useQueries({
    queries: explore.seedIds.map((id) => ({
      queryKey: ["entities", id],
      queryFn: () => entitiesService.getById(id),
      staleTime: 30_000,
      // a remembered starting point may be gone: the graph fetch drops it, no not-found page
      throwOnError: false,
      retry: false,
    })),
  });
  const seeds = explore.seedIds.map((id, i) => ({
    id,
    label:
      seedEntities[i]?.data?.displayName ?? (graph?.hasNode(id) ? String(graph.getNodeAttribute(id, "label")) : null),
  }));
  const removeSeed = (id: string) => {
    explore.removeSeed(id);
    if (selectedId === id) setSelectedId(null);
    setSelectedEdge(null);
  };
  const selectNode = (id: string) => {
    setSelectedEdge(null);
    setSelectedId(id);
  };
  const startFrom = (id: string) => {
    setChosenView("explore");
    explore.addSeed(id);
    setSelectedId(id);
  };
  const multiSet = new Set(multiIds);
  const selectAllVisible = () => {
    const graph = explore.built?.graph;
    if (!graph) return;
    setMultiIds(
      graph.filterNodes(
        (id, attrs) =>
          !explore.hiddenIds.has(id) &&
          !explore.timeHiddenIds.has(id) &&
          explore.filters.entityTypes.includes(attrs.entityType) &&
          !explore.filters.hiddenSelectorTypes.includes(attrs.selectorType)
      )
    );
  };
  // Ctrl/Cmd+A selects every node on screen, Esc clears -- not while typing in a field.
  useEffect(() => {
    if (view !== "explore") return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest("input, textarea, [contenteditable=true], [role=dialog]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        selectAllVisible();
      } else if (e.key === "Escape") {
        setMultiIds([]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const toggleMulti = (id: string) =>
    setMultiIds((prev) => (prev.includes(id) ? prev.filter((m) => m !== id) : [...prev, id]));
  const withMulti = (action: (ids: string[]) => void) => () => {
    action(multiIds);
    setMultiIds([]);
  };

  const selectedIsEvent =
    !!selectedId &&
    !!explore.built?.graph.hasNode(selectedId) &&
    explore.built.graph.getNodeAttribute(selectedId, "entityType") === "event";
  // The selected node's connections in datasets the reader can't open: one stand-in per dataset, names only.
  const restrictedConnections = useRestrictedEvidence(
    selectedId ?? "",
    "relationship",
    !!selectedId && !selectedIsEvent
  );
  const restrictedLabels = restrictedConnections.data?.count
    ? [
        ...restrictedConnections.data.datasets.map((dataset) => `Connections in ${dataset.name}`),
        ...(restrictedConnections.data.hiddenDatasetCount
          ? [
              `Connections in ${restrictedConnections.data.hiddenDatasetCount} ${restrictedConnections.data.hiddenDatasetCount === 1 ? "dataset" : "datasets"} you can't see`,
            ]
          : []),
      ]
    : undefined;
  const selectedIsSeed = selectedId ? explore.seedIds.includes(selectedId) : false;
  const selectedIsExpanded = selectedId ? explore.expandedSet.has(selectedId) : false;
  const selectorCountOf = (id: string | null) =>
    id && explore.filters.rollUp && explore.built?.graph.hasNode(id)
      ? Number(explore.built.graph.getNodeAttribute(id, "selectorCount") ?? 0)
      : 0;
  const isUnrolled = (id: string | null) => !!id && explore.filters.unrolledIds.includes(id);
  const toggleSelectors = (id: string) =>
    explore.setFilters({
      ...explore.filters,
      unrolledIds: isUnrolled(id)
        ? explore.filters.unrolledIds.filter((u) => u !== id)
        : [...explore.filters.unrolledIds, id],
    });
  const ctxIsSeed = contextTarget ? explore.seedIds.includes(contextTarget.id) : false;
  const ctxIsExpanded = contextTarget ? explore.expandedSet.has(contextTarget.id) : false;

  const handleSelect = (id: string | null) => {
    if (id && explore.pathMode) {
      explore.pushPathAnchor(id);
      return;
    }
    setMultiIds([]);
    setSelectedEdge(null);
    setSelectedId(id);
  };

  return (
    <div className="relative mx-auto flex h-full w-full max-w-400 flex-col px-6 pb-6 pt-5">
      <PageHeader
        eyebrow="Graph"
        icon={<Waypoints size={12} className="text-primary/70" />}
        value={datasetIds.length === 0 ? "No dataset selected" : undefined}
        actions={
          <div className="flex items-center gap-2">
            <TooltipProvider delayDuration={150}>
              <ButtonGroup>
                {VIEWS.map((option) => (
                  <Tooltip key={option.value}>
                    <TooltipTrigger asChild>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-pressed={view === option.value}
                        onClick={() => setChosenView(option.value)}
                        className={cn(
                          "h-8 gap-1.5 text-xs",
                          view === option.value && "bg-accent text-accent-foreground"
                        )}
                      >
                        <option.icon size={13} />
                        {option.label}
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent className="max-w-64 text-xs">{option.info}</TooltipContent>
                  </Tooltip>
                ))}
              </ButtonGroup>
            </TooltipProvider>
            <DatasetSelect
              datasetIds={datasetIds}
              onChange={(ids) => {
                setDatasetIds(ids);
                explore.reset();
                setSelectedId(null);
                setSelectedEdge(null);
              }}
            />
          </div>
        }
      />

      {view === "overview" ? (
        <div className="mt-4 min-h-0 flex-1">
          <GraphOverviewView
            datasetIds={datasetIds}
            onExplore={startFrom}
            onExploreMany={(ids) => {
              setChosenView("explore");
              explore.addSeeds(ids);
            }}
          />
        </div>
      ) : (
        <>
          <div className="mt-4 shrink-0">
            <GraphToolbar
              datasetIds={datasetIds}
              pathMode={explore.pathMode}
              onTogglePathMode={explore.togglePathMode}
              pathAnchorCount={explore.pathAnchors.length}
              onExportPng={() => setExportNonce((n) => n + 1)}
              onSelectAll={selectAllVisible}
              timeBarOpen={timeBarOpen}
              timeFiltered={!!explore.filters.dateFrom || !!explore.filters.dateTo}
              onToggleTimeBar={() => setTimeBarOpen((v) => !v)}
              onAddSeed={explore.addSeed}
              onBrowse={() => setBrowseOpen(true)}
              seeds={seeds.filter((seed) => seed.label !== null)}
              onRemoveSeed={removeSeed}
              onSelectSeed={selectNode}
              onHighlightChange={explore.setHighlightQuery}
              onReset={() => {
                explore.reset();
                setSelectedId(null);
                setSelectedEdge(null);
              }}
              visibleNodeCount={explore.visibleNodeCount}
              nodeCount={explore.nodeCount}
              edgeCount={explore.edgeCount}
              visibleEdgeCount={explore.visibleEdgeCount}
              truncatedCount={explore.truncatedIds.size}
            />
          </div>

          {timeBarOpen && explore.built && (
            <GraphTimeBar
              graph={explore.built.graph}
              dateFrom={explore.filters.dateFrom}
              dateTo={explore.filters.dateTo}
              onChange={(range) => explore.setFilters({ ...explore.filters, ...range })}
              onClose={() => setTimeBarOpen(false)}
            />
          )}

          {explore.pathMode && explore.pathAnchors.length === 2 && (
            <div className="mt-2 flex shrink-0 items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-1.5 text-xs text-primary">
              <Route size={13} />
              {explore.pathIds.length
                ? `Shortest path · ${explore.pathIds.length - 1} ${explore.pathIds.length - 1 === 1 ? "step" : "steps"}`
                : "No path between the two nodes"}
              <button
                type="button"
                onClick={explore.clearPath}
                className="ml-auto inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
              >
                <X size={12} /> Clear
              </button>
            </div>
          )}

          <div className="mt-3 flex min-h-0 flex-1 gap-3">
            {datasetIds.length > 0 && (
              <TooltipProvider delayDuration={150}>
                <GraphSidePanel
                  active="display"
                  onActiveChange={() => {}}
                  collapsed={panelCollapsed}
                  onCollapsedChange={setPanelCollapsed}
                  tabs={[
                    {
                      id: "display",
                      label: "Display",
                      icon: SlidersHorizontal,
                      content: (
                        <ExploreDisplayPanel
                          graph={explore.built?.graph}
                          hiddenIds={explore.hiddenIds}
                          timeHiddenIds={explore.timeHiddenIds}
                          filters={explore.filters}
                          onFiltersChange={explore.setFilters}
                          colorMode={explore.colorMode}
                          onColorModeChange={explore.setColorMode}
                          sizeMode={explore.sizeMode}
                          onSizeModeChange={explore.setSizeMode}
                          labelsMode={labelsMode}
                          onLabelsModeChange={setLabelsMode}
                          labelDensity={labelDensity}
                          onLabelDensityChange={setLabelDensity}
                          layout={explore.layout}
                          onLayoutChange={explore.setLayout}
                          onRelayout={explore.relayout}
                          liveLayout={liveLayout}
                          onToggleLiveLayout={() => setLiveLayout((v) => !v)}
                          hiddenCount={explore.hiddenIds.size}
                          onUnhideAll={explore.unhideAll}
                        />
                      ),
                    },
                  ]}
                />
              </TooltipProvider>
            )}

            <div className="relative z-0 min-w-0 flex-1">
              {datasetIds.length === 0 ? (
                <EmptyState
                  icon={Database}
                  title="Choose datasets"
                  body="The graph is scoped to the datasets you pick. Choose one or more in the top bar."
                />
              ) : explore.seedIds.length === 0 ? (
                <StartingPoints
                  overview={overview}
                  onPick={startFrom}
                  onBrowse={() => setBrowseOpen(true)}
                  onOpenOverview={() => setChosenView("overview")}
                />
              ) : explore.isError && !explore.built ? (
                <PageError
                  title="Couldn’t build the graph"
                  body="Loading the connections failed for every starting point. This is usually temporary — try again."
                  onRetry={explore.reset}
                />
              ) : explore.isLoading && !explore.built ? (
                <div className="relative h-full rounded-xl border border-border bg-background">
                  <LoadingRing active label="Building graph" />
                </div>
              ) : explore.built ? (
                <NetworkCanvas
                  built={explore.built}
                  restrictedLabels={selectedIsEvent ? undefined : restrictedLabels}
                  hiddenIds={explore.hiddenIds}
                  timeHiddenIds={explore.timeHiddenIds}
                  timeWindow={explore.timeWindow}
                  multiIds={multiSet}
                  visibleTypes={explore.filters.entityTypes}
                  hiddenSelectorTypes={explore.filters.hiddenSelectorTypes}
                  visibleRelTypes={explore.filters.relationshipTypes}
                  labelsMode={labelsMode}
                  labelDensity={labelDensity}
                  colorMode={explore.colorMode}
                  sizeMode={explore.sizeMode}
                  liveLayout={liveLayout}
                  selectedId={selectedId}
                  selectedEdgeId={selectedEdge?.id ?? null}
                  highlightIds={explore.highlightIds}
                  pathIds={explore.pathIds}
                  pathAnchors={explore.pathAnchors}
                  exportNonce={exportNonce}
                  onSelect={handleSelect}
                  onToggleMulti={toggleMulti}
                  onSelectEdge={(e) => {
                    if (e) setSelectedId(null);
                    setSelectedEdge(e);
                  }}
                  onNodeContextMenu={setContextTarget}
                  onDragEnd={explore.pinPosition}
                  onExpand={explore.expand}
                />
              ) : (
                <EmptyState
                  icon={Share2}
                  title={explore.filters.relationshipTypes.length === 0 ? "No relationships ticked" : "No connections"}
                  body={
                    explore.filters.relationshipTypes.length === 0
                      ? "Every relationship type is unticked, so there is nothing to draw. Tick some under Relationships in the Display panel, or Select all."
                      : "None of the starting points have relationships with the current settings. Try turning on Events under Nodes or Automated addresses, or ticking more under Relationships."
                  }
                />
              )}
              {explore.built && <LoadingRing active={explore.isFetching} label="Updating graph" />}

              {multiIds.length > 0 && explore.built && (
                <GraphSelectionBar
                  count={multiIds.length}
                  onExpand={withMulti(explore.expandMany)}
                  onIsolate={withMulti(explore.isolateMany)}
                  onHide={withMulti(explore.hideMany)}
                  onAddSeeds={withMulti(explore.addSeeds)}
                  onConnect={() => setConnectEnds({ srcId: multiIds[0], dstId: multiIds[1] })}
                  onSaveGroup={(() => {
                    const people = multiIds.filter(
                      (id) =>
                        explore.built?.graph.hasNode(id) &&
                        explore.built.graph.getNodeAttribute(id, "entityType") === "person"
                    );
                    return people.length && datasetIds[0]
                      ? () =>
                          setSaveTarget({
                            datasetId: datasetIds[0],
                            defaultName: "",
                            sourceLabel: "your selection",
                            evidence: "analyst_set",
                            personIds: people,
                          })
                      : undefined;
                  })()}
                  onClear={() => setMultiIds([])}
                />
              )}
            </div>

            {selectedId && selectedIsEvent && (
              <EventNodeInspector
                key={selectedId}
                eventId={selectedId}
                isExpanded={selectedIsExpanded}
                onClose={() => setSelectedId(null)}
                onExpand={explore.expand}
                onCollapse={explore.collapse}
                onHide={(id) => {
                  explore.hide(id);
                  setSelectedId(null);
                }}
                onIsolate={explore.isolate}
              />
            )}

            {selectedId && !selectedIsEvent && (
              <NodeInspector
                key={selectedId}
                entityId={selectedId}
                graph={graph}
                isSeed={selectedIsSeed}
                isExpanded={selectedIsExpanded}
                isTruncated={explore.truncatedIds.has(selectedId)}
                selectorCount={selectorCountOf(selectedId)}
                isUnrolled={isUnrolled(selectedId)}
                onToggleSelectors={toggleSelectors}
                onClose={() => setSelectedId(null)}
                onSelect={selectNode}
                onAddSeed={explore.addSeed}
                onRemoveSeed={removeSeed}
                onExpand={explore.expand}
                onCollapse={explore.collapse}
                onHide={(id) => {
                  explore.hide(id);
                  setSelectedId(null);
                }}
                onIsolate={explore.isolate}
              />
            )}

            {!selectedId && selectedEdge && (
              <EdgeInspector key={selectedEdge.id} edge={selectedEdge} onClose={() => setSelectedEdge(null)} />
            )}
          </div>
        </>
      )}

      <CreateRelationshipDialog ends={connectEnds} datasetIds={datasetIds} onClose={() => setConnectEnds(null)} />
      <SaveGroupDialog target={saveTarget} onClose={() => setSaveTarget(null)} />
      <EntityBrowseDialog
        open={browseOpen}
        onOpenChange={setBrowseOpen}
        datasetIds={datasetIds}
        onPick={(ids) => {
          setChosenView("explore");
          explore.addSeeds(ids);
        }}
      />

      {view === "explore" && contextTarget && explore.built && (
        <GraphContextMenu
          target={contextTarget}
          isSeed={ctxIsSeed}
          isExpanded={ctxIsExpanded}
          pathMode={explore.pathMode}
          selectorCount={selectorCountOf(contextTarget.id)}
          isUnrolled={isUnrolled(contextTarget.id)}
          onToggleSelectors={toggleSelectors}
          onAddRelationship={(id) => setConnectEnds({ srcId: id })}
          onClose={() => setContextTarget(null)}
          onInspect={selectNode}
          onExpand={explore.expand}
          onCollapse={explore.collapse}
          onAddSeed={explore.addSeed}
          onRemoveSeed={removeSeed}
          onIsolate={explore.isolate}
          onHide={(id) => {
            explore.hide(id);
            if (selectedId === id) setSelectedId(null);
          }}
          onPathAnchor={explore.pushPathAnchor}
        />
      )}
    </div>
  );
}
