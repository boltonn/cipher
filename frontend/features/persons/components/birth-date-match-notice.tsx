"use client";

import { Button } from "@/components/ui/button";
import { usePersonMergeCandidates } from "@/features/persons/hooks/use-persons";
import { MERGE_REASON_LABELS } from "@/features/persons/types";
import { GitMerge } from "lucide-react";
import Link from "next/link";

/**
 * People with this person's full date of birth and an agreeing name: probably the same person
 * (e.g. their passport and their driving licence). Renders nothing when there are none.
 */
export function BirthDateMatchNotice({
  personId,
  onReview,
}: {
  personId: string;
  onReview: (otherId: string) => void;
}) {
  const { data: candidates = [] } = usePersonMergeCandidates(personId);
  const matches = candidates.filter((candidate) => candidate.reasons.includes("sameDateOfBirth"));
  if (!matches.length) return null;
  return (
    <div className="rounded-lg border border-annotation/30 bg-annotation/[0.04] p-3">
      <p className="flex items-center gap-2 text-xs font-medium">
        <GitMerge size={13} className="text-annotation" />
        Possibly the same person
      </p>
      <p className="mt-1 text-[11px] text-muted-foreground">
        Same full date of birth and a matching name. Merge if they are one person; nothing changes until you do.
      </p>
      <ul className="mt-2 space-y-1.5">
        {matches.map((match) => (
          <li key={match.id} className="flex items-center gap-2 text-xs">
            <Link href={`/persons/${match.id}`} className="truncate font-medium text-foreground hover:underline">
              {match.name || "Unnamed"}
            </Link>
            <span className="shrink-0 text-[11px] text-annotation">
              {match.reasons.map((reason) => MERGE_REASON_LABELS[reason]).join(" · ")}
            </span>
            <Button size="sm" variant="outline" className="ml-auto h-7 text-xs" onClick={() => onReview(match.id)}>
              Review merge
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
