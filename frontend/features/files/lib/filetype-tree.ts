import type { FilterTreeNode } from "@/components/filter-group";
import { filetypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { humanize } from "@/lib/utils";

/** A filetype group in the plural, as a filter names it ("Documents", "Emails"). */
const GROUP_LABELS: Record<string, string> = {
  application: "Applications",
  archive: "Archives",
  audio: "Audio",
  code: "Code",
  contact: "Contacts",
  document: "Documents",
  email: "Emails",
  executable: "Programs",
  font: "Fonts",
  image: "Images",
  table: "Tables",
  text: "Text files",
  unknown: "Unknown",
  video: "Videos",
};

export const filetypeGroupLabel = (group: string) => {
  const label = GROUP_LABELS[group] ?? humanize(group);
  return label.charAt(0).toUpperCase() + label.slice(1);
};

/** A filetype as people write it: `pdf` -> PDF. */
export const filetypeLabel = (filetype: string) => filetype.toUpperCase();

/** Filetype counts (`filetypeGroup`, `filetype`, `fileCount`) as a Type tree: groups by size, their filetypes under them. */
export function filetypeTree(
  facets: { filetypeGroup: string; filetype: string; fileCount: number }[]
): FilterTreeNode[] {
  const groups = new Map<string, FilterTreeNode & { count: number }>();
  for (const { filetypeGroup, filetype, fileCount } of facets) {
    const node = groups.get(filetypeGroup) ?? {
      value: filetypeGroup,
      label: filetypeGroupLabel(filetypeGroup),
      Icon: filetypeGroupIcon(filetypeGroup),
      count: 0,
      children: [],
    };
    node.count += fileCount;
    node.children?.push({ value: filetype, label: filetypeLabel(filetype), count: fileCount });
    groups.set(filetypeGroup, node);
  }
  return [...groups.values()].sort((a, b) => b.count - a.count);
}
