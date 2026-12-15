"use client";

import { TagsInput } from "@/components/tags-input";
import { humanize } from "@/lib/utils";
import { type ComponentProps, useState } from "react";
import { toast } from "sonner";
import { tagService } from "../api";
import { useTagDefinitions } from "../hooks/use-tag-definitions";
import { useTagProvenance } from "../hooks/use-tag-provenance";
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
};

/** What a label that starts a step did: queued copies, or nothing because the step already ran there. */
function stepMessage({ step, pending, found }: TagStepStatus): string {
  const name = humanize(step).toLowerCase();
  const copies = (n: number) => (n === 1 ? "1 copy" : `${n} copies`);
  if (pending) return `Queued ${copies(pending)} for ${name} reading on its next run`;
  if (found) return `Already read by ${name} reading, so nothing was queued`;
  return `Nothing queued for ${name} reading`;
}

/**
 * `TagsInput` over the shared tag vocabulary: a dropdown of existing tags with what each means, new
 * names go through a dialog asking for a description, and each chip says who/what set it (removing
 * another user's asks first). Adding a tag that starts a step (e.g. `identity_document`) reports, after
 * the save, what the backend queued.
 */
export function ProvenanceTagsInput({ target, targetType, onChange, ...props }: ProvenanceTagsInputProps) {
  const kind = target?.targetType ?? targetType ?? "content";
  const provenance = useTagProvenance(target);
  const { data: definitions = [] } = useTagDefinitions(kind);
  const [creating, setCreating] = useState<string | null>(null);
  const byName = new Map(definitions.map((tag) => [tag.name, tag]));
  const iconOf = tagIconLookup(definitions);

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
      <TagsInput
        {...props}
        {...provenance}
        onChange={(tags) => void change(tags)}
        suggestions={definitions.map((tag) => tag.name)}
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
