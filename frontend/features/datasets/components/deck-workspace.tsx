"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { Pagination } from "@/components/pagination";
import { SearchInput } from "@/components/search-input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { DatasetMembers } from "@/features/datasets/components/dataset-members";
import type { Dataset } from "@/features/datasets/types";
import { DatasetEntityBreakdown } from "@/features/entities/components/dataset-entity-breakdown";
import { EntityTypeBadge } from "@/features/entities/components/entity-type-badge";
import { useDetachEntity, useEntityList } from "@/features/entities/hooks/use-entities";
import type { Entity, EntitySearchParameters, EntityType } from "@/features/entities/types";
import { useIsAdmin, useMyDatasetIds } from "@/features/users/hooks/use-me";
import { Globe, Layers, Network, PieChart, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { entityLabel } from "@/features/entities/lib/entity-label";

const PAGE_SIZE = 25;
const TYPES: { value: EntityType | undefined; label: string }[] = [
  { value: undefined, label: "All" },
  { value: "person", label: "People" },
  { value: "organization", label: "Organizations" },
  { value: "location", label: "Places" },
  { value: "group", label: "Groups" },
  { value: "selector", label: "Selectors" },
];

/** A deck: the knowledge analysts collected into it, instead of a file tree and pipeline. */
export function DeckWorkspace({ deck }: { deck: Dataset }) {
  const isAdmin = useIsAdmin();
  const { data: memberOf = [] } = useMyDatasetIds();
  const canEdit = isAdmin || memberOf.includes(deck.id);
  const [params, setParams] = useState<EntitySearchParameters>({
    datasetIds: [deck.id],
    limit: PAGE_SIZE,
    page: 1,
    sortBy: "displayName",
    sortOrder: "asc",
  });
  const { data, isPending } = useEntityList(params);
  const update = (change: Partial<EntitySearchParameters>) =>
    setParams((current) => ({ ...current, page: 1, ...change }));

  return (
    <div className="relative mx-auto max-w-400 px-6 pb-20 pt-5">
      <PageHeader>
        <div className="flex flex-col">
          <Link
            href="/datasets"
            className="text-xs font-medium text-muted-foreground transition-colors hover:text-primary"
          >
            Datasets
          </Link>
          <span className="font-mono text-xs text-primary/80">{deck.name}</span>
        </div>
      </PageHeader>

      <div className="mt-4 flex items-start justify-between gap-4 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex items-center gap-2.5">
            <Layers size={16} className="text-primary" />
            <h1 className="text-xl font-bold text-foreground">{deck.name}</h1>
            <Badge variant="outline" className="h-6 border-border bg-muted/40 px-2 text-xs text-muted-foreground">
              Deck
            </Badge>
            {deck.isOpen && (
              <Badge
                variant="outline"
                className="h-6 gap-1 border-border bg-muted/40 px-2 text-xs text-muted-foreground"
              >
                <Globe size={12} /> Open to everyone
              </Badge>
            )}
          </div>
          <p className="text-sm text-muted-foreground">
            {deck.description ||
              "A collection of knowledge. Add entities from their pages with Add to deck; members of this deck can see them."}
          </p>
        </div>
        <Button
          asChild
          variant="outline"
          size="sm"
          className="h-9 shrink-0 gap-2 border-border/50 bg-muted/40 text-xs font-medium text-muted-foreground hover:text-primary"
        >
          <Link href={`/graph?datasetId=${deck.id}`}>
            <Network size={14} /> Graph
          </Link>
        </Button>
      </div>

      {isAdmin && <DatasetMembers datasetId={deck.id} />}

      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl lg:col-span-1">
          <div className="mb-4 flex items-center gap-2 text-muted-foreground">
            <PieChart size={14} className="text-primary" />
            <h2 className="text-[11px] font-semibold uppercase tracking-wide">What it holds</h2>
          </div>
          <DatasetEntityBreakdown datasetId={deck.id} />
        </div>

        <div className="flex flex-col gap-3 lg:col-span-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={params.query ?? ""}
              onSearch={(query) => update({ query: query || undefined })}
              placeholder="Search this deck"
              ariaLabel="Search this deck"
              className="h-10 w-72"
            />
            <div className="flex flex-wrap gap-1">
              {TYPES.map((type) => (
                <Button
                  key={type.label}
                  size="sm"
                  variant={params.entityType === type.value ? "secondary" : "ghost"}
                  onClick={() => update({ entityType: type.value })}
                  className="h-8 text-xs"
                >
                  {type.label}
                </Button>
              ))}
            </div>
          </div>

          {!isPending && (data?.total ?? 0) === 0 ? (
            <EmptyState
              icon={Layers}
              title={params.query || params.entityType ? "Nothing matches" : "This deck is empty"}
              body={
                params.query || params.entityType
                  ? "Try another name or type."
                  : "Open a person, organization or other entity and choose Add to deck."
              }
            />
          ) : (
            <div className="overflow-hidden rounded-xl border border-border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Type</TableHead>
                    <TableHead>Also in</TableHead>
                    {canEdit && <TableHead className="w-10" />}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(data?.data ?? []).map((entity) => (
                    <DeckRow key={entity.id} entity={entity} deckId={deck.id} canEdit={canEdit} />
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          <Pagination
            currentPage={params.page}
            totalItems={data?.total ?? 0}
            itemsPerPage={PAGE_SIZE}
            onPageChange={(page) => setParams((current) => ({ ...current, page }))}
            isLoading={isPending}
          />
        </div>
      </div>
    </div>
  );
}

function DeckRow({ entity, deckId, canEdit }: { entity: Entity; deckId: string; canEdit: boolean }) {
  const detach = useDetachEntity(entity.id);
  const others = entity.datasetIds.filter((id) => id !== deckId).length;
  return (
    <TableRow>
      <TableCell>
        <Link href={`/entities/${entity.id}`} className="font-medium text-foreground hover:text-primary">
          {entityLabel(entity.displayName)}
        </Link>
      </TableCell>
      <TableCell>
        <EntityTypeBadge
          type={entity.entityType}
          detail={entity.selectorType ?? null}
          subtype={entity.selectorSubtype ?? null}
        />
      </TableCell>
      <TableCell className="text-xs text-muted-foreground">
        {others === 0 ? "Only here" : `${others} other dataset${others === 1 ? "" : "s"}`}
      </TableCell>
      {canEdit && (
        <TableCell>
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Remove ${entity.displayName} from this deck`}
            disabled={detach.isPending || others === 0}
            title={
              others === 0 ? "Its only dataset -- it would be hidden from everyone but admins" : "Remove from this deck"
            }
            onClick={() => detach.mutate(deckId)}
            className="h-8 w-8 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
          >
            <X size={14} />
          </Button>
        </TableCell>
      )}
    </TableRow>
  );
}
