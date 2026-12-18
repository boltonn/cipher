import { filesService } from "@/features/files/api";
import type { FileRecord } from "@/features/files/types";
import { useQuery } from "@tanstack/react-query";

const NO_ATTACHMENTS: FileRecord[] = [];

/** The email's true attachments as stored files, in path order -- not the images its body shows. Read from
 * the stored `isAttachment` flag, so it loads alongside the email instead of waiting for it to be parsed. */
export function useEmailAttachments(fileId: string | undefined): FileRecord[] {
  const { data = NO_ATTACHMENTS } = useQuery({
    queryKey: ["files", fileId, "attachments"],
    queryFn: () => filesService.getChildren(fileId as string, { attachmentsOnly: true }),
    enabled: !!fileId,
    staleTime: 60_000,
  });
  return data;
}
