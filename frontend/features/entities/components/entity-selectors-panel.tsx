"use client";

import { Pagination } from "@/components/pagination";
import { EntitySelectors } from "@/features/entities/components/entity-selectors";
import { useEntitySelectorsPage } from "@/features/entities/hooks/use-entities";
import { Loader2 } from "lucide-react";
import { useState } from "react";

const PAGE_SIZE = 5;

/** Paged <EntitySelectors> for the entity dossier: each selector with where its value was found. */
export function EntitySelectorsPanel({ entityId }: { entityId: string }) {
  const [page, setPage] = useState(1);
  const { data, isPending, isFetching } = useEntitySelectorsPage(entityId, page, PAGE_SIZE);

  if (isPending) {
    return <Loader2 size={16} className="animate-spin text-muted-foreground" />;
  }

  return (
    <div className="space-y-2">
      <EntitySelectors
        entityId={entityId}
        selectors={data?.data ?? []}
        selectorMentions={data?.selectorMentions ?? []}
      />
      {(data?.total ?? 0) > PAGE_SIZE && (
        <Pagination
          variant="compact"
          showRange
          currentPage={page}
          totalItems={data?.total ?? 0}
          itemsPerPage={PAGE_SIZE}
          isLoading={isFetching}
          onPageChange={setPage}
        />
      )}
    </div>
  );
}
