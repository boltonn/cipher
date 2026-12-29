import type { FiletypeBreakdownItem } from "@/features/datasets/types";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { filetypeGroupLabel } from "@/features/files/lib/filetype-tree";
import { cn } from "@/lib/utils";

/** How many files there are of each kind, on one line: the kinds that don't fit are left off. */
export function FiletypeCounts({ items, className }: { items: FiletypeBreakdownItem[]; className?: string }) {
  return (
    <ul
      className={cn(
        "flex h-4 min-w-0 flex-wrap items-center gap-x-4 overflow-hidden text-xs text-muted-foreground tabular-nums",
        className
      )}
    >
      {items.map(({ filetype, count }) => (
        <li key={filetype} className="flex h-4 shrink-0 items-center gap-1.5">
          <FiletypeGroupIcon filetypeGroup={filetype} className="size-3.5" />
          {filetypeGroupLabel(filetype)} <span className="text-foreground">{count.toLocaleString()}</span>
        </li>
      ))}
    </ul>
  );
}
