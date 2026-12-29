import { FilterPill, FilterTree, treeSummary, type FilterTreeSelection } from "@/components/filter-group";
import type { FiletypeSelection } from "@/features/datasets/request-types";
import type { FiletypeBreakdownItem } from "@/features/datasets/types";
import { filetypeTree } from "@/features/files/lib/filetype-tree";

/** The only files any analytic may read: whole kinds or single types. Everything is ticked until the user unticks some. */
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
  const everything: FilterTreeSelection = { groups: nodes.map((node) => node.value), items: [] };
  const selection = files ? { groups: files.filetypeGroups, items: files.filetypes } : everything;
  const choose = ({ groups, items }: FilterTreeSelection) => {
    const isAll = nodes.every((node) => groups.includes(node.value));
    onChange(isAll ? null : { filetypeGroups: groups, filetypes: items, excludeFiletypes: [] });
  };
  return (
    <FilterPill
      menu
      label="File types"
      summary={files ? (treeSummary(nodes, selection) ?? "None") : "All"}
      active={files !== null}
      onClear={() => onChange(null)}
    >
      <FilterTree nodes={nodes} selection={selection} onChange={choose} heading="Only ticked files are read" />
    </FilterPill>
  );
}
