"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useRenameNameGroup } from "@/features/entities/hooks/use-mentions";
import type { UnresolvedNameGroup } from "@/features/entities/types";
import { PencilLine } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

/**
 * Fix a name the extractor read too long, for the whole group at once: `Greg Wexley - Hilltop Boys`
 * becomes `Greg Wexley` in every mention, which then joins that name's group.
 */
export function EditNameGroupName({
  group,
  disabled,
  onDone,
}: {
  group: UnresolvedNameGroup;
  disabled?: boolean;
  onDone?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(group.surface);
  const rename = useRenameNameGroup();
  const trimmed = name.trim();
  const unchanged = !trimmed || trimmed === group.surface.trim();

  const save = () => {
    if (unchanged) return;
    rename.mutate(
      { datasetId: group.datasetId, normalizedValue: group.normalizedValue, name: trimmed },
      {
        onSuccess: ({ renamed, skipped }) => {
          toast.success(
            `Changed ${renamed.toLocaleString()} mention${renamed === 1 ? "" : "s"} to “${trimmed}”` +
              (skipped ? `; ${skipped.toLocaleString()} don't contain it and were left as they are` : "")
          );
          setOpen(false);
          onDone?.();
        },
      }
    );
  };

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setName(group.surface);
      }}
    >
      <PopoverTrigger asChild>
        <Button
          size="sm"
          variant="ghost"
          disabled={disabled}
          className="h-7 gap-1 px-2 text-[11px] text-muted-foreground"
          title="The name was read too long (a team or title stuck to it): cut it down in every mention"
        >
          <PencilLine size={12} /> Edit name
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 space-y-2 p-3" align="end">
        <p className="text-xs text-muted-foreground">
          Keep only the part that is the name. Every mention of this group changes, then joins that name&apos;s
          group.
        </p>
        <form
          className="flex gap-1.5"
          onSubmit={(event) => {
            event.preventDefault();
            save();
          }}
        >
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            autoComplete="off"
            autoFocus
            aria-label="Name"
            className="h-8 text-sm"
          />
          <Button type="submit" size="sm" className="h-8" disabled={unchanged || rename.isPending}>
            Save
          </Button>
        </form>
      </PopoverContent>
    </Popover>
  );
}
