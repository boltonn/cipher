"use client";

import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useCreateDeck, useDataset, useDatasetsList } from "@/features/datasets/api";
import { useAttachEntities, useDetachEntity } from "@/features/entities/hooks/use-entities";
import { useIsAdmin, useMyDatasetIds } from "@/features/users/hooks/use-me";
import { cn } from "@/lib/utils";
import { Database, Layers, Lock, Plus, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

/**
 * Which datasets and decks an entity belongs to (a member of any one can see it), with
 * "Add to deck" and removal for the ones you're a member of. The entity is one shared record,
 * so its datasets are listed even when you can't open them.
 */
export function EntityDatasets({
  entityId,
  datasetIds,
  className,
}: {
  entityId: string;
  datasetIds: string[];
  className?: string;
}) {
  const isAdmin = useIsAdmin();
  const { data: memberOf = [] } = useMyDatasetIds();
  const canWrite = (id: string) => isAdmin || memberOf.includes(id);

  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="mr-1 text-xs text-muted-foreground underline decoration-dotted underline-offset-2">
            Datasets:
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">
          Anyone with access to at least one of these datasets sees this entity. Evidence from a dataset you can&apos;t
          access (documents, faces, events, sources) shows as restricted.
        </TooltipContent>
      </Tooltip>
      {datasetIds.map((datasetId) => (
        <DatasetChip
          key={datasetId}
          entityId={entityId}
          datasetId={datasetId}
          canRemove={canWrite(datasetId) && datasetIds.length > 1}
        />
      ))}
      <AddToDeck entityIds={[entityId]} exclude={datasetIds} />
    </div>
  );
}

const CHIP = "inline-flex h-7 items-center gap-1.5 rounded-md border border-border bg-muted/40 pl-2.5 text-xs";

function DatasetChip({ entityId, datasetId, canRemove }: { entityId: string; datasetId: string; canRemove: boolean }) {
  const { data: dataset, isError } = useDataset(datasetId, { quiet: true });
  const detach = useDetachEntity(entityId);

  if (isError || (dataset && !dataset.hasAccess)) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span className={cn(CHIP, "pr-2.5 text-muted-foreground")}>
            <Lock size={12} className="shrink-0" aria-label="No access" />
            {dataset?.name ?? "Restricted dataset"}
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">
          {dataset
            ? `You don't have access to ${dataset.name}. Ask an admin to add you.`
            : "A dataset you don't have access to."}
        </TooltipContent>
      </Tooltip>
    );
  }

  const Icon = dataset?.kind === "deck" ? Layers : Database;
  return (
    <span className={cn(CHIP, "pr-1.5 text-foreground")}>
      <Icon size={12} className="shrink-0 text-muted-foreground" />
      <Link href={`/datasets/${datasetId}`} className="hover:text-primary">
        {dataset?.name ?? "…"}
      </Link>
      {canRemove && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Remove from ${dataset?.name ?? "dataset"}`}
              disabled={detach.isPending}
              onClick={() => detach.mutate(datasetId)}
              className="rounded p-0.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <X size={12} />
            </button>
          </TooltipTrigger>
          <TooltipContent>Remove from {dataset?.name}</TooltipContent>
        </Tooltip>
      )}
    </span>
  );
}

/** Add entities to a deck you're a member of, or to a new deck named in the search box. */
export function AddToDeck({
  entityIds,
  exclude = [],
  onDone,
}: {
  entityIds: string[];
  exclude?: string[];
  onDone?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const isAdmin = useIsAdmin();
  const { data: memberOf = [] } = useMyDatasetIds();
  const { data: decks } = useDatasetsList({ kind: "deck", limit: 100, sortBy: "name", sortOrder: "asc" });
  const attach = useAttachEntities();
  const createDeck = useCreateDeck();
  const choices = (decks?.data ?? []).filter(
    (deck) => !exclude.includes(deck.id) && (isAdmin || memberOf.includes(deck.id))
  );
  const name = query.trim();
  const isNew = name.length > 0 && !(decks?.data ?? []).some((d) => d.name.toLowerCase() === name.toLowerCase());

  const addTo = (datasetId: string, deckName: string) =>
    attach.mutate(
      { entityIds, datasetId },
      {
        onSuccess: ({ attached }) => {
          toast.success(
            attached === 0 ? `Already in ${deckName}` : `Added ${attached === 1 ? "" : `${attached} `}to ${deckName}`
          );
          setOpen(false);
          setQuery("");
          onDone?.();
        },
      }
    );

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 gap-1 px-2 text-xs font-medium text-muted-foreground hover:text-primary"
        >
          <Plus size={12} /> Add to deck
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-0">
        <Command>
          <CommandInput placeholder="Find or name a deck" value={query} onValueChange={setQuery} />
          <CommandList>
            <CommandEmpty>No decks yet. Type a name to create one.</CommandEmpty>
            {choices.length > 0 && (
              <CommandGroup heading="Your decks">
                {choices.map((deck) => (
                  <CommandItem
                    key={deck.id}
                    value={deck.name}
                    disabled={attach.isPending}
                    onSelect={() => addTo(deck.id, deck.name)}
                  >
                    <Layers size={13} className="text-muted-foreground" />
                    <span className="truncate">{deck.name}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
            {isNew && (
              <>
                <CommandSeparator />
                <CommandGroup>
                  <CommandItem
                    value={`create ${name}`}
                    disabled={createDeck.isPending || attach.isPending}
                    onSelect={() =>
                      createDeck.mutate(
                        { name },
                        {
                          onSuccess: (deck) => addTo(deck.id, deck.name),
                        }
                      )
                    }
                  >
                    <Plus size={13} className="text-primary" />
                    <span className="truncate">New deck “{name}”</span>
                  </CommandItem>
                </CommandGroup>
              </>
            )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
