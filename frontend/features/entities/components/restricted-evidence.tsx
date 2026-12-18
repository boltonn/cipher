"use client";

import { useRestrictedEvidence } from "@/features/entities/hooks/use-restricted-evidence";
import type { RestrictedEvidence, RestrictedEvidenceKind } from "@/features/entities/types";
import { cn } from "@/lib/utils";
import { Lock } from "lucide-react";

const NOUNS: Record<RestrictedEvidenceKind, [string, string]> = {
  mention: ["mention", "mentions"],
  face: ["face", "faces"],
  identityDocument: ["identity document", "identity documents"],
  event: ["event", "events"],
  relationship: ["connection", "connections"],
};

/** Where it is: the discoverable datasets by name, the others unnamed ("Restricted demo and 1 dataset you can't see"). */
function whereItIs(evidence: RestrictedEvidence): string {
  const hidden = evidence.hiddenDatasetCount;
  const names = [
    ...evidence.datasets.map((dataset) => dataset.name),
    ...(hidden ? [`${hidden} ${hidden === 1 ? "dataset" : "datasets"} you can't see`] : []),
  ];
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
}

/** The evidence of one kind about an entity that sits only in datasets the reader can't see -- counts, never content. */
export function RestrictedEvidenceNote({
  entityId,
  kind,
  className,
}: {
  entityId: string;
  kind: RestrictedEvidenceKind;
  className?: string;
}) {
  const { data: evidence } = useRestrictedEvidence(entityId, kind);
  if (!evidence?.count) return null;
  const [one, many] = NOUNS[kind];
  return (
    <div
      className={cn(
        "flex items-start gap-2 rounded-lg border border-dashed border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground",
        className
      )}
    >
      <Lock size={13} className="mt-px shrink-0" aria-hidden />
      <p>
        <span className="font-medium text-foreground">
          {evidence.count} more {evidence.count === 1 ? one : many}
        </span>{" "}
        you don&apos;t have access to, in {whereItIs(evidence)}.
      </p>
    </div>
  );
}

/** Whether there is restricted evidence of a kind, so an otherwise empty section still shows its note. */
export function useHasRestrictedEvidence(entityId: string, kind: RestrictedEvidenceKind): boolean {
  return Boolean(useRestrictedEvidence(entityId, kind).data?.count);
}
