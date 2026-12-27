import {
  Contact,
  File as FileIcon,
  FileArchive,
  FileAudio,
  FileCode,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  Mail,
  type LucideIcon,
  type LucideProps,
} from "lucide-react";

const GROUP_ICONS: Record<string, LucideIcon> = {
  archive: FileArchive,
  audio: FileAudio,
  code: FileCode,
  contact: Contact,
  document: FileText,
  email: Mail,
  image: FileImage,
  table: FileSpreadsheet,
  text: FileText,
  video: FileVideo,
};

/** The icon component of a filetype group, for places that take an icon (filter options). */
export function filetypeGroupIcon(filetypeGroup: string | undefined): LucideIcon {
  return (filetypeGroup && GROUP_ICONS[filetypeGroup]) || FileIcon;
}

/** The icon of a filetype group (`document`, `email`, `table`, ...), the same everywhere a file is shown. */
export function FiletypeGroupIcon({ filetypeGroup, ...props }: { filetypeGroup?: string } & LucideProps) {
  const Icon = (filetypeGroup && GROUP_ICONS[filetypeGroup]) || FileIcon;
  return <Icon aria-hidden="true" {...props} />;
}
