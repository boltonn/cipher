import type { Dataset } from "@/features/datasets/types";
import { ChevronRight } from "lucide-react";
import Link from "next/link";

const UP = "truncate transition-colors hover:text-primary";

/** The left of the header on a page below Datasets: the way back up, and the page's own name. */
export function DatasetBreadcrumb({ dataset, title }: { dataset?: Pick<Dataset, "id" | "name">; title: string }) {
  return (
    <div className="flex min-w-0 flex-col">
      <span className="flex min-w-0 items-center gap-1 text-xs font-medium text-muted-foreground">
        <Link href="/datasets" className={UP}>
          Datasets
        </Link>
        {dataset && (
          <>
            <ChevronRight size={12} className="shrink-0" />
            <Link href={`/datasets/${dataset.id}`} className={UP}>
              {dataset.name}
            </Link>
          </>
        )}
      </span>
      <span className="truncate font-mono text-xs text-primary/80">{title}</span>
    </div>
  );
}
