"use client";

import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { useElementWidth, useInlineThumbnailSidebar } from "@/components/viewers/document-viewer-sidebar";
import { EntityMentionText } from "@/features/entities/components/entity-mention-text";
import type { FacePublic } from "@/features/faces/types";
import { FileImageDetails, useFileImageDetails } from "@/features/images/components/image-details";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { cn } from "@/lib/utils";
import { Check, CheckCheck, Loader2, PencilLine, ScanText } from "lucide-react";
import { type ReactNode, useState } from "react";
import { filesService, useFile, useFileText, useSetMentionsChecked } from "../api";
import type { FileBrowserItem, FileLocationTarget } from "../types";
import { FileSidePanel } from "./file-side-panel";
import { FileTextCorrection } from "./file-text-correction";
import { FileViewerContent, useFileViewerData } from "./file-viewer-content";
import { type PageBlocksControl, useTextRegions } from "./page-blocks";
import { usePlateRegions } from "@/features/plates/components/plate-regions";

const MODES = [
  { value: "view", label: "View" },
  { value: "text", label: "Text" },
] as const;

type FileMode = (typeof MODES)[number]["value"];

interface FileWorkspaceProps {
  file: FileBrowserItem & { id: string };
  /** Char offset of a mention to open the Text view at (a search result, an entity's Sources row). */
  focusOffset?: number;
  /** Where the View opens (a PDF page / box, a cited passage). */
  locationTarget?: FileLocationTarget;
  /** Face to pre-select when the file is an analysed image. */
  focusFaceId?: string;
  onFindSimilarFace?: (faceId: string) => void;
  onCreatePersonFromFace?: (face: FacePublic) => void;
  /** Above the side panel (the dialog's title, id and file page link). */
  panelHeader?: ReactNode;
  /** Over the viewer (the dialog's previous / next arrows). */
  viewerOverlay?: ReactNode;
  className?: string;
}

/**
 * A file as the app shows it everywhere: View (the file itself, with the OCR text regions to outline and, for an
 * admin, correct) or Text (its extracted text with entity mentions, correctable by an admin) beside the Details /
 * Comments panel. The file page and the file
 * viewer dialog both render this, so a preview is exactly the file page.
 */
export function FileWorkspace({
  file,
  focusOffset,
  locationTarget,
  focusFaceId,
  onFindSimilarFace,
  onCreatePersonFromFace,
  panelHeader,
  viewerOverlay,
  className,
}: FileWorkspaceProps) {
  const { image, selection } = useFileImageDetails(
    { id: file.id, filetypeGroup: file.filetypeGroup },
    { focusFaceId, onFindSimilarFace }
  );
  const { data: fileText } = useFileText(file.id);
  const setMentionsChecked = useSetMentionsChecked(file.id);
  const isMentionsChecked = !!fileText?.dateMentionsChecked;
  const datasetId = useFile(file.id).data?.datasetId;
  const isAdmin = useIsAdmin();
  const canCorrect = isAdmin && (fileText?.ocrPages.length ?? 0) > 0;
  const [isCorrecting, setCorrecting] = useState(false);
  const textRegions = useTextRegions(file.id);
  const plates = usePlateRegions(file);
  const [mode, setMode] = useState<FileMode>(focusOffset != null ? "text" : "view");
  const [lastFocus, setLastFocus] = useState(focusOffset);
  if (focusOffset !== lastFocus) {
    setLastFocus(focusOffset);
    if (focusOffset != null) setMode("text");
  }

  return (
    <div
      className={cn("flex min-h-0 flex-1 flex-col overflow-y-auto bg-card md:flex-row md:overflow-hidden", className)}
    >
      <section className="group/viewer relative flex min-h-[70vh] min-w-0 flex-1 flex-col md:min-h-0">
        <div className="flex shrink-0 items-center border-b border-border bg-muted/30 px-3 py-2">
          <ButtonGroup>
            {MODES.map((option) => (
              <Button
                key={option.value}
                type="button"
                variant="outline"
                size="sm"
                aria-pressed={mode === option.value}
                onClick={() => setMode(option.value)}
                className={cn(
                  "h-7 border-border px-3 text-xs",
                  mode === option.value
                    ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                    : "bg-muted/40 text-muted-foreground hover:text-foreground"
                )}
              >
                {option.label}
              </Button>
            ))}
          </ButtonGroup>
          {mode === "view" && (textRegions.isAvailable || plates.isAvailable) && (
            <div className="ml-3 flex items-center gap-1">
              {textRegions.controls}
              {plates.controls}
            </div>
          )}
          {mode === "text" && !!fileText?.imagePages.length && (
            <span className="ml-3 flex items-center gap-1.5 text-[11px] text-annotation">
              <ScanText size={12} />
              {fileText.imagePages.length} image-based page{fileText.imagePages.length === 1 ? "" : "s"} ·{" "}
              {fileText.ocrModel ? `text by OCR (${fileText.ocrModel})` : "no OCR text yet"}
            </span>
          )}
          {mode === "text" && fileText?.isContentCorrected && (
            <span
              className="ml-3 text-[11px] text-muted-foreground"
              title="An analyst corrected this OCR text; pipeline re-runs keep it"
            >
              Corrected text
            </span>
          )}
          {mode === "text" && fileText && !isCorrecting && (
            <div className="ml-auto flex items-center gap-2">
              <Button
                variant={isMentionsChecked ? "secondary" : "outline"}
                size="sm"
                className="h-7 gap-1.5 text-xs"
                disabled={setMentionsChecked.isPending}
                title={
                  isMentionsChecked
                    ? "Every name, organization, place and address here is marked right; click to undo"
                    : "Mark every highlight here as right (after fixing any), so retraining can use this text"
                }
                onClick={() => setMentionsChecked.mutate(!isMentionsChecked)}
              >
                {isMentionsChecked ? <CheckCheck size={12} /> : <Check size={12} />}
                {isMentionsChecked ? "Mentions checked" : "Mark mentions checked"}
              </Button>
              {canCorrect && (
                <Button variant="outline" size="sm" className="h-7 gap-1.5 text-xs" onClick={() => setCorrecting(true)}>
                  <PencilLine size={12} /> Correct text
                </Button>
              )}
            </div>
          )}
        </div>
        <div className="relative min-h-0 flex-1 bg-muted/40">
          {mode === "view" ? (
            <FileView
              key={file.id}
              file={file}
              locationTarget={locationTarget}
              imageOverlayBoxes={selection.overlayBoxes}
              pageBlocks={textRegions.pageBlocks}
              imageLayers={plates.layer}
            />
          ) : isCorrecting && fileText ? (
            <FileTextCorrection fileId={file.id} text={fileText.text} onDone={() => setCorrecting(false)} />
          ) : datasetId ? (
            <EntityMentionText
              fileId={file.id}
              datasetId={datasetId}
              focusOffset={focusOffset != null && Number.isFinite(focusOffset) ? focusOffset : undefined}
              className="h-full overflow-auto"
            />
          ) : (
            <div className="flex items-center justify-center gap-2 py-10 text-xs text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Resolving dataset…
            </div>
          )}
          {viewerOverlay}
        </div>
        {textRegions.dialogs}
        {plates.dialogs}
      </section>
      <aside className="flex w-full shrink-0 flex-col border-t border-border bg-popover md:w-100 md:border-l md:border-t-0">
        {panelHeader}
        <div className="min-h-0 flex-1 p-4 md:overflow-y-auto">
          <FileSidePanel
            file={file}
            imageDetails={
              image && (
                <FileImageDetails
                  image={image}
                  selection={selection}
                  fileId={file.id}
                  onCreatePerson={onCreatePersonFromFace}
                />
              )
            }
          />
        </div>
      </aside>
    </div>
  );
}

/** The file as its own viewer shows it: image, PDF, email with its attachments, and so on. */
function FileView({
  file,
  locationTarget,
  imageOverlayBoxes,
  pageBlocks,
  imageLayers,
}: {
  file: FileBrowserItem & { id: string };
  locationTarget?: FileLocationTarget;
  imageOverlayBoxes?: Parameters<typeof FileViewerContent>[0]["imageOverlayBoxes"];
  pageBlocks?: PageBlocksControl;
  imageLayers?: ReactNode;
}) {
  const fileUrl = filesService.getFileUrl(file.id);
  const viewerData = useFileViewerData(file, fileUrl);
  const [viewerRef, viewerWidth] = useElementWidth<HTMLDivElement>();
  const sidebarFitsInline = useInlineThumbnailSidebar(viewerWidth);
  return (
    <div ref={viewerRef} className="h-full">
      <FileViewerContent
        file={file}
        fileUrl={fileUrl}
        sidebarFitsInline={sidebarFitsInline}
        locationTarget={locationTarget}
        imageOverlayBoxes={imageOverlayBoxes}
        pageBlocks={pageBlocks}
        imageLayers={imageLayers}
        {...viewerData}
      />
    </div>
  );
}
