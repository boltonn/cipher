"use client";

import { Button } from "@/components/ui/button";
import { EntityTypeBadge } from "@/features/entities/components/entity-type-badge";
import { INSPECTOR_SHELL } from "@/features/graph/components/node-inspector";
import {
  OUTLIER_SCORE,
  communityColor,
} from "@/features/graph/lib/build-overview-network";
import type { CommunitySummary, OverviewNode } from "@/features/graph/types";
import {
  AffinityFigure,
  BridgingFigure,
  OutlierFigure,
} from "@/features/graph/components/info-figures";
import { CreateRelationshipDialog } from "@/features/graph/components/create-relationship-dialog";
import { InfoHint } from "@/features/graph/components/graph-controls";
import { percent } from "@/features/graph/lib/community-explain";
import {
  ExternalLink,
  Plus,
  Target,
  Sparkles,
  UsersRound,
  X,
} from "lucide-react";
import { useState } from "react";
import Link from "next/link";

interface OverviewNodeInspectorProps {
  node: OverviewNode;
  community: CommunitySummary | undefined;
  /** 1 = most important node of the dataset */
  importanceRank: number;
  nodeCount: number;
  onClose: () => void;
  onFocusCommunity: (community: number) => void;
  onExplore: (id: string) => void;
  datasetIds: string[];
  /** how this node's email splits across communities */
  affinity: { community: number; weight: number; share: number }[];
}

export function OverviewNodeInspector({
  node,
  community,
  importanceRank,
  nodeCount,
  onClose,
  onFocusCommunity,
  onExplore,
  affinity,
  datasetIds,
}: OverviewNodeInspectorProps) {
  const [addOpen, setAddOpen] = useState(false);
  const m = node.metrics;
  const stats = [
    {
      label: "Sent",
      value: m.weightOut.toLocaleString(),
      hint: `to ${m.degreeOut.toLocaleString()} addresses`,
    },
    {
      label: "Received",
      value: m.weightIn.toLocaleString(),
      hint: `from ${m.degreeIn.toLocaleString()}`,
    },
    {
      label: "Importance",
      value: importanceRank ? `#${importanceRank.toLocaleString()}` : "–",
      hint: importanceRank
        ? `of ${nodeCount.toLocaleString()} in its community`
        : "outside this community",
    },
    {
      label: "Bridging",
      value: m.betweenness.toFixed(2),
      hint: "0 = none, 1 = most",
      info: (
        <InfoHint
          figure={<BridgingFigure />}
          text="How much this node sits on the shortest paths between others: high means groups that would otherwise be apart connect through it."
        />
      ),
    },
  ];
  const isOutlier = m.anomalyScore >= OUTLIER_SCORE;

  return (
    <aside className={INSPECTOR_SHELL}>
      <div className="flex items-center justify-between border-b border-border/50 px-3 py-2">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Node
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="text-muted-foreground hover:text-foreground"
        >
          <X size={13} />
        </button>
      </div>

      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-3">
        <div className="flex flex-col gap-1.5">
          <p className="break-words text-sm font-semibold text-foreground">
            {node.displayName}
          </p>
          <EntityTypeBadge type={node.entityType} />
        </div>

        <dl className="grid grid-cols-2 gap-2">
          {stats.map((s) => (
            <div
              key={s.label}
              className="rounded-lg border border-border/50 bg-muted/20 px-2 py-1.5"
            >
              <dt className="flex items-center gap-1 text-[11px] text-muted-foreground">
                {s.label}
                {"info" in s && s.info}
              </dt>
              <dd className="text-sm font-semibold tabular-nums text-foreground">
                {s.value}
              </dd>
              <dd className="text-[11px] text-muted-foreground">{s.hint}</dd>
            </div>
          ))}
        </dl>

        {community && (
          <button
            type="button"
            onClick={() => onFocusCommunity(community.community)}
            className="flex flex-col gap-1 rounded-lg border border-annotation/30 bg-annotation/5 px-2.5 py-2 text-left hover:bg-annotation/10"
          >
            <span className="flex items-center gap-1.5 text-[11px] font-medium text-annotation">
              <Sparkles size={11} /> Community
              <span
                className="size-2 rounded-full"
                style={{ background: communityColor(community.community) }}
              />
              {community.coreSize.toLocaleString()} members
            </span>
            <span className="text-xs text-foreground">
              {community.topMembers.join(", ")}
            </span>
          </button>
        )}

        {m.fixedGroupId && (
          <Link
            href={`/entities/${m.fixedGroupId}`}
            className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-[11px] text-muted-foreground hover:text-foreground"
          >
            <UsersRound size={12} />
            Kept in this community by a group you saved
          </Link>
        )}

        {affinity.length > 0 && (
          <div className="space-y-1.5">
            <p className="flex items-center gap-1 text-[11px] font-medium text-muted-foreground">
              Why this community
              <InfoHint
                figure={<AffinityFigure />}
                text="Where this node's email goes, by community. It sits in the community it shares most of its email with; a split means it straddles groups."
              />
            </p>
            {affinity.slice(0, 4).map((a) => (
              <button
                key={a.community}
                type="button"
                onClick={() => onFocusCommunity(a.community)}
                className="flex w-full items-center gap-2 text-[11px] text-muted-foreground hover:text-foreground"
              >
                <span
                  className="size-2 shrink-0 rounded-full"
                  style={{ background: communityColor(a.community) }}
                />
                <span className="w-6 text-left">{a.community}</span>
                <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                  <span
                    className="block h-full rounded-full bg-annotation/70"
                    style={{ width: percent(a.share) }}
                  />
                </span>
                <span className="w-9 text-right tabular-nums">
                  {percent(a.share)}
                </span>
              </button>
            ))}
          </div>
        )}

        <div
          className={
            isOutlier
              ? "rounded-lg border border-annotation/40 bg-annotation/10 px-2.5 py-2"
              : "rounded-lg border border-border/50 px-2.5 py-2"
          }
        >
          <p className="flex items-center gap-1.5 text-[11px] font-medium text-annotation">
            <Sparkles size={11} />{" "}
            {m.isPeripheral
              ? "Not scored (one contact)"
              : `Outlier score · ${m.anomalyScore.toFixed(2)}`}
            {!m.isPeripheral && (
              <InfoHint
                figure={<OutlierFigure />}
                text="Model output (isolation forest): how unlike everyone else this node behaves, from 0 (typical) to 1 (most unusual), with the features that stand out. A lead to look at, not a finding."
              />
            )}
          </p>
          {m.anomalyReasons.length > 0 ? (
            <ul className="mt-1 list-inside list-disc text-xs text-foreground">
              {m.anomalyReasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          ) : (
            !m.isPeripheral && (
              <p className="mt-1 text-xs text-muted-foreground">
                Nothing stands out.
              </p>
            )
          )}
        </div>

        <div className="mt-auto flex flex-col gap-2">
          <Button size="sm" onClick={() => onExplore(node.id)}>
            <Target size={13} /> Use as a seed
          </Button>
          <Button size="sm" variant="outline" onClick={() => setAddOpen(true)}>
            <Plus size={13} /> Add relationship
          </Button>
          <Button size="sm" variant="outline" asChild>
            <Link href={`/entities/${node.id}`}>
              <ExternalLink size={13} /> Open entity
            </Link>
          </Button>
        </div>
      </div>
      <CreateRelationshipDialog
        ends={addOpen ? { srcId: node.id } : null}
        datasetIds={datasetIds}
        onClose={() => setAddOpen(false)}
      />
    </aside>
  );
}
