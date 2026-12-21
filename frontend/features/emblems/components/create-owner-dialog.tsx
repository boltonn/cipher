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
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { EmblemImage } from "@/features/emblems/components/emblem-image";
import { useAssignEmblems } from "@/features/emblems/hooks/use-emblems";
import type { Emblem } from "@/features/emblems/types";
import { entitiesService } from "@/features/entities/api";
import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { humanErrorMessage } from "@/lib/api-client";
import { useMutation } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { Building2, Loader2 } from "lucide-react";
import { useState } from "react";

export interface CreateOwnerTarget {
  emblems: Emblem[];
}

/** Create the organization (or club) an unidentified emblem belongs to, and assign the emblems to it. */
export function CreateOwnerDialog({ target, onClose }: { target: CreateOwnerTarget | null; onClose: () => void }) {
  return (
    <Dialog open={!!target} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        {target && <CreateOwnerForm key={target.emblems[0]?.id} target={target} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

/** Every dataset the emblems were found in: the new owner belongs to all of them. */
function ownerDatasetIds({ emblems }: CreateOwnerTarget) {
  return [...new Set(emblems.flatMap((emblem) => emblem.datasetIds))];
}

function CreateOwnerForm({ target, onClose }: { target: CreateOwnerTarget; onClose: () => void }) {
  const suggestedOwner = target.emblems.find((emblem) => emblem.suggestedOwner)?.suggestedOwner;
  const wordmark = target.emblems.find((emblem) => emblem.wordmark)?.wordmark;
  const [name, setName] = useState((suggestedOwner ?? wordmark ?? "").trim());
  const [isClub, setIsClub] = useState(false);
  const assign = useAssignEmblems(onClose);
  const datasetIds = ownerDatasetIds(target);
  const create = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: async () => {
      const displayName = name.trim();
      if (isClub) {
        const [first, ...rest] = datasetIds;
        const { entity } = await entitiesService.createGroup({
          datasetId: first,
          name: displayName,
          kind: "club",
          memberIds: [],
        });
        for (const datasetId of rest) await entitiesService.attach([entity.id], datasetId);
        return entity;
      }
      return entitiesService.create({ datasetIds, entityType: "organization", displayName, source: "manual" });
    },
    onSuccess: (entity) =>
      assign.mutate({
        emblemIds: target.emblems.map((emblem) => emblem.id),
        entityId: entity.id,
        entityName: entity.displayName ?? name.trim(),
      }),
  });
  const save = () => name.trim() && datasetIds.length > 0 && create.mutate();
  const isSaving = create.isPending || assign.isPending;

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <Building2 size={16} /> Create owner
        </DialogTitle>
        <DialogDescription>
          {`The new ${isClub ? "club" : "organization"} gets ${target.emblems.length === 1 ? "this emblem" : "these emblems"}. Look-alikes found later are proposed for it, for review.`}
        </DialogDescription>
      </DialogHeader>
      <div className="space-y-3">
        <div className="flex gap-2">
          {target.emblems.slice(0, 4).map((emblem) => (
            <EmblemImage key={emblem.id} emblem={emblem} className="h-16 w-16 rounded-md border border-border" />
          ))}
        </div>
        <Field>
          <FieldLabel htmlFor="emblem-owner-name">Name</FieldLabel>
          <Input
            id="emblem-owner-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && save()}
            placeholder="Organization name"
            autoFocus
          />
          {suggestedOwner && <p className="text-[11px] text-annotation">Looks like: {suggestedOwner}</p>}
          {wordmark && <p className="text-[11px] text-annotation">Written in it: {wordmark}</p>}
        </Field>
        <div className="flex items-center justify-between">
          <Label htmlFor="emblem-owner-club" className="text-xs font-medium text-muted-foreground">
            It&apos;s a club (a group with members), not an organization
          </Label>
          <Switch id="emblem-owner-club" checked={isClub} onCheckedChange={setIsClub} />
        </div>
        {datasetIds.length === 0 && (
          <Alert variant="destructive">
            <AlertDescription>These emblems aren&apos;t in a dataset you can add to.</AlertDescription>
          </Alert>
        )}
        {create.isError && (
          <Alert variant="destructive">
            <AlertDescription>
              {isAxiosError(create.error) ? humanErrorMessage(create.error) : create.error.message}
            </AlertDescription>
          </Alert>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={save} disabled={!name.trim() || datasetIds.length === 0 || isSaving} className="gap-1.5">
          {isSaving && <Loader2 size={14} className="animate-spin" />}
          Create and assign
        </Button>
      </DialogFooter>
    </>
  );
}
