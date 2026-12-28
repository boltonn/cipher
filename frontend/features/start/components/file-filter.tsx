import { FilterPill, FilterTree, treeSummary, type FilterTreeSelection } from "@/components/filter-group";
import type { FiletypeSelection } from "@/features/datasets/request-types";
import type { FiletypeBreakdownItem } from "@/features/datasets/types";
import { filetypeTree } from "@/features/files/lib/filetype-tree";

/** The only files any analytic may read: whole kinds or single types. Unset, each reads all it can. */
export function FileFilter({
  files,
  filetypes,
  onChange,
}: {
  files: FiletypeSelection | null;
  /** The dataset's files that some analytic reads. */
  filetypes: FiletypeBreakdownItem[];
  onChange: (files: FiletypeSelection | null) => void;
}) {
  const nodes = filetypeTree(
    filetypes.flatMap(({ filetype, filetypeGroup, count }) =>
      filetypeGroup ? [{ filetype, filetypeGroup, fileCount: count }] : []
    )
  );
  const selection: FilterTreeSelection = { groups: files?.filetypeGroups ?? [], items: files?.filetypes ?? [] };
  const choose = ({ groups, items }: FilterTreeSelection) => {
    const isAll = nodes.every((node) => groups.includes(node.value));
    onChange(
      isAll || (!groups.length && !items.length)
        ? null
        : { filetypeGroups: groups, filetypes: items, excludeFiletypes: [] }
    );
  };
  return (
    <FilterPill
      menu
      label="File types"
      summary={treeSummary(nodes, selection) ?? "All"}
      active={files !== null}
      onClear={() => onChange(null)}
    >
      <FilterTree nodes={nodes} selection={selection} onChange={choose} heading="Run on these files only" />
    </FilterPill>
  );
}
