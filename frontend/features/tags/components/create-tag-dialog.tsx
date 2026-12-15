"use client";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useQuery } from "@tanstack/react-query";
import { Loader2, Sparkles } from "lucide-react";
import { useState } from "react";
import { z } from "zod";
import { tagService } from "../api";
import { useCreateTagDefinition } from "../hooks/use-tag-definitions";
import { suggestTagIcon, TagIcon } from "../tag-icons";
import { similarTagNames, tagName } from "../tag-name";
import type { TagDefinition, TagTargetType } from "../types";
import { TagChip } from "./tag-chips";
import { TagIconPicker } from "./tag-icon-picker";

const FIELD_LABEL = "text-[11px] uppercase tracking-wide text-muted-foreground";

const tagSchema = z.object({
  name: z
    .string()
    .trim()
    .max(64, "64 characters at most")
    .refine((name) => tagName(name).length > 0, "Name the tag"),
  description: z.string().trim().min(1, "Say what the tag means, so others apply it the same way").max(500),
});

type TagErrors = Partial<Record<keyof z.infer<typeof tagSchema>, string>>;

interface CreateTagDialogProps {
  /** The name typed in the tag field; null closes the dialog. */
  name: string | null;
  targetType: TagTargetType;
  /** The vocabulary, to point at similar tags before a near-duplicate is made. */
  definitions: TagDefinition[];
  onOpenChange: (open: boolean) => void;
  /** A tag to apply: the one just created, or an existing one picked instead. */
  onChosen: (name: string) => void;
}

/** A new tag for the shared vocabulary: its name, what it means and an icon, with similar tags offered first. */
export function CreateTagDialog({ name, targetType, definitions, onOpenChange, onChosen }: CreateTagDialogProps) {
  return (
    <Dialog open={name !== null} onOpenChange={onOpenChange}>
      <DialogContent className="bg-card border-border sm:max-w-md" onClick={(e) => e.stopPropagation()}>
        <DialogHeader>
          <DialogTitle>New tag</DialogTitle>
          <DialogDescription className="text-xs">
            Tags are shared by everyone. The description shows in every tag picker.
          </DialogDescription>
        </DialogHeader>
        {name !== null && (
          <CreateTagForm
            key={name}
            initialName={name}
            targetType={targetType}
            definitions={definitions}
            onCancel={() => onOpenChange(false)}
            onChosen={onChosen}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

type SimilarTag = { name: string; description: string | null; icon: string | null; reason: "name" | "meaning" };

function CreateTagForm({
  initialName,
  targetType,
  definitions,
  onCancel,
  onChosen,
}: {
  initialName: string;
  targetType: TagTargetType;
  definitions: TagDefinition[];
  onCancel: () => void;
  onChosen: (name: string) => void;
}) {
  const [draft, setDraft] = useState({ name: initialName, description: "" });
  const [checked, setChecked] = useState(draft);
  const [icon, setIcon] = useState<string | null>(null);
  const [errors, setErrors] = useState<TagErrors>({});
  const create = useCreateTagDefinition();
  const stored = tagName(draft.name);
  const suggestedIcon = suggestTagIcon(draft.name, draft.description);
  const meaning = useQuery({
    queryKey: ["tags", "similar", targetType, tagName(checked.name), checked.description.trim()],
    queryFn: () =>
      tagService.similar({ targetType, name: tagName(checked.name), description: checked.description.trim() }),
    enabled: tagName(checked.name).length > 0,
    staleTime: Infinity,
  });
  const byName = new Map(definitions.map((tag) => [tag.name, tag]));
  const similar: SimilarTag[] = similarTagNames(draft.name, [...byName.keys()]).map((name) => ({
    name,
    description: byName.get(name)?.description ?? null,
    icon: byName.get(name)?.icon ?? null,
    reason: "name",
  }));
  for (const tag of meaning.data ?? []) {
    if (!similar.some((s) => s.name === tag.name)) similar.push({ ...tag, reason: "meaning" });
  }
  const check = () => setChecked(draft);

  const submit = () => {
    const parsed = tagSchema.safeParse(draft);
    if (!parsed.success) {
      setErrors(Object.fromEntries(parsed.error.issues.map((issue) => [issue.path[0], issue.message])) as TagErrors);
      return;
    }
    const existing = byName.get(stored);
    if (existing?.description || existing?.isBuiltIn) {
      setErrors({ name: `“${stored}” already exists; use it from the list below` });
      return;
    }
    setErrors({});
    create.mutate(
      { name: stored, description: parsed.data.description, targetType, icon },
      { onSuccess: (tag) => onChosen(tag.name) }
    );
  };

  return (
    <>
      <div className="space-y-4">
        <Field data-invalid={!!errors.name}>
          <FieldLabel htmlFor="tag-name" className={FIELD_LABEL}>
            Name
          </FieldLabel>
          <div className="flex w-full items-center gap-2">
            <TagIconPicker value={icon} onChange={setIcon} suggested={suggestedIcon} className="size-9" />
            <div className="min-w-0 flex-1">
              <Input
                id="tag-name"
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                onBlur={check}
                aria-invalid={!!errors.name}
                autoComplete="off"
                className="bg-muted/40 border-border text-sm"
              />
            </div>
          </div>
          <div className="flex min-h-6 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>
              Saved as <code className="rounded bg-muted px-1 py-0.5 text-foreground">{stored || "…"}</code>
            </span>
            {suggestedIcon && icon !== suggestedIcon && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setIcon(suggestedIcon)}
                className="h-6 gap-1.5 px-2 text-xs"
              >
                <TagIcon icon={suggestedIcon} className="size-3.5" />
                Use suggested icon
              </Button>
            )}
          </div>
          <FieldError errors={errors.name ? [{ message: errors.name }] : undefined} />
        </Field>
        <Field data-invalid={!!errors.description}>
          <FieldLabel htmlFor="tag-description" className={FIELD_LABEL}>
            Description
          </FieldLabel>
          <Textarea
            id="tag-description"
            value={draft.description}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            onBlur={check}
            aria-invalid={!!errors.description}
            placeholder="What it means and when to use it"
            rows={3}
            autoFocus
            className="bg-muted/40 border-border text-sm"
          />
          <FieldDescription className="text-xs">E.g. “A boarding pass or e-ticket for a flight.”</FieldDescription>
          <FieldError errors={errors.description ? [{ message: errors.description }] : undefined} />
        </Field>
        {similar.length > 0 && (
          <div className="space-y-3 rounded-lg border border-border bg-muted/30 p-3">
            <p className="text-xs font-medium text-foreground">Similar tags already exist. Use one if it fits.</p>
            {similar.slice(0, 5).map((tag) => (
              <div key={tag.name} className="flex items-start gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <TagChip tag={tag.name} icon={tag.icon} />
                    {tag.reason === "meaning" ? (
                      <span className="flex items-center gap-1 text-[11px] text-annotation">
                        <Sparkles className="size-3" /> Similar meaning
                      </span>
                    ) : (
                      <span className="text-[11px] text-muted-foreground">
                        {tag.name === stored ? "Same name" : "Similar name"}
                      </span>
                    )}
                  </div>
                  <p className="line-clamp-2 text-xs text-muted-foreground">
                    {tag.description ?? "No description yet"}
                  </p>
                </div>
                <Button type="button" variant="outline" size="sm" onClick={() => onChosen(tag.name)}>
                  Use this tag
                </Button>
              </div>
            ))}
          </div>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onCancel} className="text-muted-foreground">
          Cancel
        </Button>
        <Button onClick={submit} disabled={create.isPending}>
          {create.isPending && <Loader2 className="animate-spin" />}
          Add tag
        </Button>
      </DialogFooter>
    </>
  );
}
