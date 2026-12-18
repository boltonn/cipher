"use client";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CommentSection } from "@/features/comments/components/comment-section";
import { FileEventsSection } from "@/features/events/components/file-events-section";
import { FileIdentityDocuments } from "@/features/identity-documents/components/file-identity-documents";
import { cn } from "@/lib/utils";
import { HardDrive, MessageSquare } from "lucide-react";
import type { FileBrowserItem } from "../types";
import { FileMetadataPanel } from "./file-metadata-panel";
import { FileSummary } from "./file-summary";
import { FileTagsEditor } from "./file-tags-editor";

/** A file's Details (summary, identity documents and events found in it, metadata, where it was found, tags) and
 * Comments -- the right-hand panel of `FileWorkspace` (the file page and the file viewer dialog) and the search preview. */
export function FileSidePanel({
  file,
  imageDetails,
  className,
}: {
  file: FileBrowserItem;
  /** The image analysis (similar images, faces, camera) when the file is an analysed image. */
  imageDetails?: React.ReactNode;
  className?: string;
}) {
  return (
    <Tabs defaultValue="details" className={cn("w-full", className)}>
      <TabsList className="w-full bg-muted/50 border border-border/50 h-10 p-1">
        <TabsTrigger value="details" className="flex-1 text-xs font-medium data-[state=active]:bg-primary">
          <HardDrive size={12} className="mr-2" /> Details
        </TabsTrigger>
        <TabsTrigger
          value="comments"
          className="flex-1 text-xs font-medium data-[state=active]:bg-primary"
          disabled={!file.id}
        >
          <MessageSquare size={12} className="mr-2" /> Comments
        </TabsTrigger>
      </TabsList>

      <TabsContent value="details" className="mt-4">
        <div className="space-y-4">
          {file.id && <FileSummary fileId={file.id} filetypeGroup={file.filetypeGroup} />}
          {imageDetails}
          {file.sha256 && <FileIdentityDocuments sha256={file.sha256} />}
          {file.id && <FileEventsSection fileId={file.id} />}
          <FileMetadataPanel file={file} />
          {file.id && <FileTagsEditor fileId={file.id} />}
        </div>
      </TabsContent>

      <TabsContent value="comments" className="mt-4">
        {file.id ? (
          <CommentSection commentableType="file" commentableId={file.id} />
        ) : (
          <p className="text-[11px] text-muted-foreground text-center italic py-4">Comments unavailable.</p>
        )}
      </TabsContent>
    </Tabs>
  );
}
