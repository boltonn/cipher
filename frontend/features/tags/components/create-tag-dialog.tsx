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
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { z } from "zod";
import { useCreateTagDefinition } from "../hooks/use-tag-definitions";
import type { TagDefinition, TagTargetType } from "../types";

const FIELD_LABEL = "text-[11px] uppercase tracking-wide text-muted-foreground";

const tagSchema = z.object({
  name: z.string().trim().min(1, "Name the tag").max(64, "64 characters at most"),
  description: z.string().trim().min(1, "Say what the tag means, so others apply it the same way").max(500),
});

type TagErrors = Partial<Record<keyof z.infer<typeof tagSchema>, string>>;

interface CreateTagDialogProps {
  /** The name typed in the tag field; null closes the dialog. */
  name: string | null;
  targetType: TagTargetType;
  /** Names already in the vocabulary, to catch a near-duplicate before the server does. */
  existing: string[];
  onOpenChange: (open: boolean) => void;
  onCreated: (tag: TagDefinition) => void;
}

/** A new tag for the shared vocabulary: its name and a description of what it means. */
export function CreateTagDialog({ name, targetType, existing, onOpenChange, onCreated }: CreateTagDialogProps) {
  return (
    <Dialog open={name !== null} onOpenChange={onOpenChange}>
      <DialogContent className="bg-card border-border sm:max-w-md" onClick={(e) => e.stopPropagation()}>
        <DialogHeader>
          <DialogTitle className="text-white tracking-wide uppercase text-xs font-semibold">New tag</DialogTitle>
          <DialogDescription className="text-xs">
            Tags are shared by everyone. The description shows in every tag picker.
          </DialogDescription>
        </DialogHeader>
        {name !== null && (
          <CreateTagForm
            key={name}
            initialName={name}
            targetType={targetType}
            existing={existing}
            onCancel={() => onOpenChange(false)}
            onCreated={onCreated}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function CreateTagForm({
  initialName,
  targetType,
  existing,
  onCancel,
  onCreated,
}: {
  initialName: string;
  targetType: TagTargetType;
  existing: string[];
  onCancel: () => void;
  onCreated: (tag: TagDefinition) => void;
}) {
  const [draft, setDraft] = useState({ name: initialName, description: "" });
  const [errors, setErrors] = useState<TagErrors>({});
  const create = useCreateTagDefinition();

  const submit = () => {
    const parsed = tagSchema.safeParse(draft);
    if (!parsed.success) {
      setErrors(
        Object.fromEntries(parsed.error.issues.map((issue) => [issue.path[0], issue.message])) as TagErrors
      );
      return;
    }
    const taken = existing.find((tag) => tag.toLowerCase() === parsed.data.name.toLowerCase());
    if (taken) {
      setErrors({ name: `“${taken}” already exists; pick it from the list instead` });
      return;
    }
    setErrors({});
    create.mutate({ ...parsed.data, targetType }, { onSuccess: onCreated });
  };

  return (
    <>
      <div className="space-y-4">
        <Field data-invalid={!!errors.name}>
          <FieldLabel htmlFor="tag-name" className={FIELD_LABEL}>
            Name
          </FieldLabel>
          <Input
            id="tag-name"
            value={draft.name}
            onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            aria-invalid={!!errors.name}
            autoComplete="off"
            className="bg-muted/40 border-border text-sm"
          />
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
            aria-invalid={!!errors.description}
            placeholder="What it means and when to use it"
            rows={3}
            autoFocus
            className="bg-muted/40 border-border text-sm"
          />
          <FieldDescription className="text-xs">E.g. “A boarding pass or e-ticket for a flight.”</FieldDescription>
          <FieldError errors={errors.description ? [{ message: errors.description }] : undefined} />
        </Field>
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
