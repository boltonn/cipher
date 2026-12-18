"use client";

import { TagsInput } from "@/components/tags-input";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { humanize } from "@/lib/utils";
import { Ban, Check, Sparkles, X } from "lucide-react";
import { type ComponentProps, type ReactNode, useState } from "react";
import { toast } from "sonner";
import { tagService } from "../api";
import { useTagDefinitions } from "../hooks/use-tag-definitions";
import { useTagProvenance } from "../hooks/use-tag-provenance";
import { DEFAULT_MIN_TAG_SCORE } from "../tag-filter";
import type { TagStepStatus, TagTarget, TagTargetType } from "../types";
import { TagIcon, tagIconLookup } from "../tag-icons";
import { CreateTagDialog } from "./create-tag-dialog";

type ProvenanceTagsInputProps = Omit<
  ComponentProps<typeof TagsInput>,
  "onChange" | "describeTag" | "confirmRemove" | "suggestions" | "describeSuggestion" | "onCreateTag"
> & {
  /** Saves the tags; return the save's promise so a step the new tag starts is reported once it is stored. */
  onChange: (tags: string[]) => void | Promise<unknown>;
  /** The tagged thing; omit for something not created yet (no history to show) and give `targetType`. */
  target?: TagTarget;
  targetType?: TagTargetType;
  /** A model's score per tag (content only): unlabelled tags at or over the threshold show as predictions. */
  tagScores?: Record<string, number>;
  /** Tags an analyst said this is not. */
  negativeTags?: string[];
  /** Label one tag: confirm a prediction (`positive`), reject it (`negative`), or clear a "not" (`null`). */
  onLabel?: (tag: string, label: "positive" | "negative" | null) => Promise<unknown>;
};

/** What a label that starts a step did: queued copies, or nothing because the step already ran there. */
function stepMessage({ step, pending, found }: TagStepStatus): string {
  const name = STEP_NAMES[step] ?? humanize(step).toLowerCase();
  const copies = (n: number) => (n === 1 ? "1 copy" : `${n} copies`);
  if (pending) return `Queued ${copies(pending)} for ${name} on its next run`;
  if (found) return `Already read by ${name}, so nothing was queued`;
  return `Nothing queued for ${name}`;
}

/** How a step a label starts is named in its message. */
const STEP_NAMES: Record<string, string> = {
  identityDocument: "identity document reading",
  ocr: "OCR",
};

/**
 * `TagsInput` over the shared tag vocabulary: a dropdown of existing tags with what each means, new
 * names go through a dialog asking for a description, and each chip says who/what set it (removing
 * another user's asks first). Adding a tag that starts a step (e.g. `identity_document`) reports, after
 * the save, what the backend queued.
 */
export function ProvenanceTagsInput({
  target,
  targetType,
  onChange,
  tagScores = {},
  negativeTags = [],
  onLabel,
  ...props
}: ProvenanceTagsInputProps) {
  const kind = target?.targetType ?? targetType ?? "content";
  const provenance = useTagProvenance(target);
  const { data: definitions = [] } = useTagDefinitions(kind);
  const [creating, setCreating] = useState<string | null>(null);
  const byName = new Map(definitions.map((tag) => [tag.name, tag]));
  const iconOf = tagIconLookup(definitions);
  const predicted = Object.entries(tagScores)
    .filter(
      ([tag, score]) => score >= DEFAULT_MIN_TAG_SCORE && !props.value.includes(tag) && !negativeTags.includes(tag)
    )
    .sort(([, a], [, b]) => b - a);
  const offered = definitions
    .map((tag) => tag.name)
    .filter((name) => !negativeTags.includes(name) && !predicted.some(([tag]) => tag === name));

  const change = async (tags: string[]) => {
    const startsStep = tags.some((name) => !props.value.includes(name) && byName.get(name)?.step);
    const saved = onChange(tags);
    if (!startsStep || !target || !(saved instanceof Promise)) return;
    try {
      await saved;
    } catch {
      return; // the save reports its own error
    }
    const statuses = await tagService.steps(target);
    for (const status of statuses.filter((s) => tags.includes(s.tag) && !props.value.includes(s.tag))) {
      toast.info(stepMessage(status));
    }
  };

  return (
    <>
      {onLabel && predicted.length > 0 && (
        <div className="space-y-1">
          <div className="text-[11px] text-muted-foreground">Predicted by a model, not yet checked</div>
          <div className="flex flex-wrap gap-1.5">
            {predicted.map(([tag, score]) => (
              <span
                key={tag}
                className="inline-flex h-6 items-center gap-1 rounded-full border border-dashed border-annotation/60 bg-annotation/10 pl-2.5 pr-1 text-xs font-medium text-annotation"
              >
                <Sparkles size={11} className="shrink-0" />
                {tag}
                <span className="tabular-nums opacity-80">{Math.round(score * 100)}%</span>
                <LabelButton label={`Confirm ${tag}`} onClick={() => void onLabel(tag, "positive")}>
                  <Check size={11} />
                </LabelButton>
                <LabelButton label={`Not ${tag}`} onClick={() => void onLabel(tag, "negative")}>
                  <X size={11} />
                </LabelButton>
              </span>
            ))}
          </div>
        </div>
      )}
      {onLabel && negativeTags.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {negativeTags.map((tag) => (
            <span
              key={tag}
              className="inline-flex h-6 items-center gap-1 rounded-full bg-muted pl-2.5 pr-1 text-xs font-medium text-muted-foreground"
            >
              <Ban size={11} className="shrink-0" />
              Not {tag}
              <LabelButton label={`Clear “not ${tag}”`} onClick={() => void onLabel(tag, null)}>
                <X size={11} />
              </LabelButton>
            </span>
          ))}
        </div>
      )}
      <TagsInput
        {...props}
        {...provenance}
        onChange={(tags) => void change(tags)}
        suggestions={onLabel ? offered : definitions.map((tag) => tag.name)}
        describeSuggestion={(tag) => byName.get(tag)?.description ?? undefined}
        renderTagIcon={(tag) => <TagIcon icon={iconOf(tag)} />}
        onCreateTag={setCreating}
      />
      <CreateTagDialog
        name={creating}
        targetType={kind}
        definitions={definitions}
        onOpenChange={(open) => !open && setCreating(null)}
        onChosen={(name) => {
          setCreating(null);
          if (!props.value.includes(name)) void change([...props.value, name]);
        }}
      />
    </>
  );
}

/** A small round icon button on a tag chip, named by its tooltip. */
function LabelButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onClick}
          aria-label={label}
          className="rounded-full p-0.5 opacity-70 hover:bg-current/10 hover:opacity-100"
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}
