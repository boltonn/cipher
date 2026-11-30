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
import { EntityBrowser } from "@/features/entities/components/entity-browser";
import { Share2 } from "lucide-react";
import { useState } from "react";

/** Pick starting points for the graph with the Entities tab's search, filters and table. */
export function EntityBrowseDialog({
  open,
  onOpenChange,
  datasetIds,
  onPick,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  datasetIds: string[];
  onPick: (ids: string[]) => void;
}) {
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const close = (next: boolean) => {
    if (!next) setPicked(new Set());
    onOpenChange(next);
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle>Choose starting points</DialogTitle>
          <DialogDescription>
            Search and filter like on the Entities page, tick the ones you want,
            then add them to the graph.
          </DialogDescription>
        </DialogHeader>
        <EntityBrowser
          datasetIds={datasetIds}
          pageSize={10}
          selectedIds={picked}
          onSelectionChange={setPicked}
          selectOnRowClick
        />
        <DialogFooter className="items-center">
          <span className="mr-auto text-xs text-muted-foreground">
            {picked.size.toLocaleString()} picked
          </span>
          <Button variant="ghost" onClick={() => close(false)}>
            Cancel
          </Button>
          <Button
            disabled={picked.size === 0}
            onClick={() => {
              onPick([...picked]);
              close(false);
            }}
            className="gap-1.5"
          >
            <Share2 size={14} /> Add to graph
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
