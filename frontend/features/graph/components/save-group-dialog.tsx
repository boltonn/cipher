"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCreateGroup } from "@/features/entities/hooks/use-entities";
import { humanErrorMessage } from "@/lib/api-client";
import { isAxiosError } from "axios";
import { Loader2, UsersRound } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

export interface SaveGroupTarget {
  datasetId: string;
  defaultName: string;
  /** what the members came from, shown in the dialog */
  sourceLabel: string;
  /** stored on each member edge */
  evidence: string;
  /** people only: only people can be members */
  personIds: string[];
}

/** Name a set of people and save it as a group (an analyst set) with them as members. */
export function SaveGroupDialog({
  target,
  onClose,
}: {
  target: SaveGroupTarget | null;
  onClose: () => void;
}) {
  return (
    <Dialog open={!!target} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        {target && (
          <SaveGroupForm
            key={target.defaultName}
            target={target}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function SaveGroupForm({
  target,
  onClose,
}: {
  target: SaveGroupTarget;
  onClose: () => void;
}) {
  const router = useRouter();
  const [name, setName] = useState(target.defaultName);
  const [description, setDescription] = useState("");
  const create = useCreateGroup();
  const count = target.personIds.length;

  const save = () =>
    create.mutate(
      {
        datasetId: target.datasetId,
        name: name.trim(),
        description: description.trim() || undefined,
        memberIds: target.personIds,
        evidence: target.evidence,
      },
      {
        onSuccess: ({ entity, memberCount }) => {
          onClose();
          toast.success(
            `Saved “${entity.displayName}” with ${memberCount} members`,
            {
              action: {
                label: "Open",
                onClick: () => router.push(`/entities/${entity.id}`),
              },
            }
          );
        },
      }
    );

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <UsersRound size={16} /> Save as group
        </DialogTitle>
        <DialogDescription>
          {count.toLocaleString()} {count === 1 ? "person" : "people"} from{" "}
          {target.sourceLabel} become its members. Organizations and addresses
          aren&apos;t added: only people can be members. Unlike a community, a
          group stays as you saved it when graph-analytics runs again.
        </DialogDescription>
      </DialogHeader>
      <div className="space-y-3">
        <Field>
          <FieldLabel htmlFor="group-name">Name</FieldLabel>
          <Input
            id="group-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && name.trim() && save()}
          />
        </Field>
        <Field>
          <FieldLabel htmlFor="group-description">Description</FieldLabel>
          <Textarea
            id="group-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional: what ties them together"
            rows={3}
          />
        </Field>
        {create.isError && (
          <Alert variant="destructive">
            <AlertDescription>
              {isAxiosError(create.error)
                ? humanErrorMessage(create.error)
                : create.error.message}
            </AlertDescription>
          </Alert>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={save}
          disabled={!name.trim() || count === 0 || create.isPending}
          className="gap-1.5"
        >
          {create.isPending && <Loader2 size={14} className="animate-spin" />}
          Save group
        </Button>
      </DialogFooter>
    </>
  );
}
