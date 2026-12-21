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
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { useAddSubUnits } from "@/features/organizations/hooks/use-organization";
import { Building2, ListTree, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

interface MakeSubUnitsDialogProps {
  units: { id: string; displayName: string | null }[];
  datasetIds: string[];
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  onDone?: () => void;
}

/** Put the picked organizations under one parent: each gets a `sub_org_of` edge to it, replacing an earlier parent. */
export function MakeSubUnitsDialog({ units, datasetIds, isOpen, onOpenChange, onDone }: MakeSubUnitsDialogProps) {
  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="border-border bg-card sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            Make {units.length}{" "}
            {units.length === 1 ? "organization a sub-organization" : "organizations sub-organizations"}
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            Choose the organization they belong to. Each is linked to it in the graph; one that already had a parent
            moves.
          </DialogDescription>
        </DialogHeader>
        <MakeSubUnitsForm
          key={String(isOpen)}
          units={units}
          datasetIds={datasetIds}
          onDone={() => {
            onOpenChange(false);
            onDone?.();
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function MakeSubUnitsForm({
  units,
  datasetIds,
  onDone,
}: {
  units: { id: string; displayName: string | null }[];
  datasetIds: string[];
  onDone: () => void;
}) {
  const [parent, setParent] = useState<{ id: string; name?: string } | null>(null);
  const addSubUnits = useAddSubUnits();
  const names = new Map(units.map((unit) => [unit.id, unit.displayName]));

  const submit = () => {
    if (!parent) return;
    addSubUnits.mutate(
      { parentId: parent.id, unitIds: units.map((unit) => unit.id) },
      {
        onSuccess: ({ moved, skipped }) => {
          if (moved)
            toast.success(
              `${moved} ${moved === 1 ? "sub-organization" : "sub-organizations"} added to ${parent.name ?? "it"}`
            );
          for (const { entityId, reason } of skipped) toast.warning(`${names.get(entityId) ?? "One"}: ${reason}`);
          onDone();
        },
      }
    );
  };

  return (
    <>
      <ul className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-border bg-muted/20 p-2">
        {units.map((unit) => (
          <li key={unit.id} className="flex items-center gap-2 truncate text-xs text-foreground">
            <Building2 size={12} className="shrink-0 text-muted-foreground" />
            <span className="truncate">{unit.displayName}</span>
          </li>
        ))}
      </ul>
      <EntityPicker
        value={parent?.id}
        valueName={parent?.name}
        entityTypes={["organization"]}
        datasetIds={datasetIds.length ? datasetIds : undefined}
        excludeIds={units.map((unit) => unit.id)}
        placeholder="Parent organization…"
        onSelect={(id, name) => setParent({ id, name })}
      />
      <DialogFooter>
        <Button variant="ghost" onClick={onDone} className="text-xs">
          Cancel
        </Button>
        <Button onClick={submit} disabled={!parent || addSubUnits.isPending} className="gap-2 text-xs">
          {addSubUnits.isPending ? <Loader2 size={14} className="animate-spin" /> : <ListTree size={14} />}
          Make sub-organizations
        </Button>
      </DialogFooter>
    </>
  );
}
