"use client";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useDataset } from "@/features/datasets/api";
import { FiletypeCounts } from "@/features/start/components/file-counts";
import { CARD } from "@/features/start/components/start-page";
import { useDriveFolder, useDriveSummary } from "@/features/start/hooks/use-start";
import type { DriveFolder } from "@/features/start/types";
import { fileCount, formatCapacity } from "@/features/start/utils";
import { cn, formatBytes } from "@/lib/utils";
import { useVirtualizer } from "@tanstack/react-virtual";
import { CheckCircle2, ChevronRight, Folder, FolderOpen, HardDrive, History, Unplug, Usb } from "lucide-react";
import Link from "next/link";
import { Fragment, useRef } from "react";

const ROW_HEIGHT_PX = 52;

/** The connected drives as cards, to choose the one with the files. */
export function DrivePicker({
  drives,
  openPath,
  onOpen,
}: {
  drives: DriveFolder[];
  openPath: string | undefined;
  onOpen: (drive: DriveFolder) => void;
}) {
  return (
    <ul className="grid gap-4 @2xl:grid-cols-2 @5xl:grid-cols-3">
      {drives.map((drive) => {
        const isOpen = drive.path === openPath;
        const size =
          drive.totalBytes !== null && drive.freeBytes !== null
            ? `${formatCapacity(drive.totalBytes - drive.freeBytes)} used of ${formatCapacity(drive.totalBytes)}`
            : "Connected";
        return (
          <li key={drive.path}>
            <button
              type="button"
              aria-pressed={isOpen}
              onClick={() => onOpen(drive)}
              className={cn(
                "flex h-20 w-full items-center gap-4 rounded-xl border px-5 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isOpen
                  ? "border-primary/50 bg-primary/10"
                  : "border-border bg-muted/40 hover:border-primary/40 hover:bg-muted/60"
              )}
            >
              <span
                className={cn(
                  "flex size-11 shrink-0 items-center justify-center rounded-full",
                  isOpen ? "bg-primary text-primary-foreground" : "bg-primary/10 text-primary"
                )}
              >
                <HardDrive className="size-5" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold text-foreground">{drive.name}</span>
                <span className="mt-0.5 block text-xs text-muted-foreground tabular-nums">{size}</span>
              </span>
              {isOpen && <CheckCircle2 className="size-5 shrink-0 text-primary" />}
            </button>
          </li>
        );
      })}
      <li className="flex h-20 items-center gap-4 rounded-xl border border-dashed border-border px-5 text-xs leading-relaxed text-muted-foreground">
        <Usb className="size-5 shrink-0" /> Another drive shows up here when you plug it in.
      </li>
    </ul>
  );
}

/** How much is in the chosen folder, and whether it was processed before. */
function FolderContents({ path }: { path: string }) {
  const { data: summary, isError } = useDriveSummary(path);
  const { data: before } = useDataset(summary?.datasetId ?? undefined, { quiet: true });
  if (isError) return <p className="text-xs text-muted-foreground">Couldn&apos;t count the files in it.</p>;
  if (!summary) return <Skeleton className="h-4 w-80" aria-label="Counting files" />;
  if (summary.isComplete && !summary.fileCount) {
    return <p className="text-xs text-warning">There are no files in it.</p>;
  }
  const more = summary.isComplete ? "" : "More than ";
  return (
    <>
      <div className="flex min-w-0 items-center gap-5 text-xs text-muted-foreground tabular-nums">
        <p className="shrink-0">
          {more}
          {fileCount(summary.fileCount)} · {formatBytes(summary.sizeBytes)}
        </p>
        <FiletypeCounts items={summary.byFiletypeGroup} />
      </div>
      {before && (
        <p className="mt-2 flex items-center gap-2 text-xs text-foreground">
          <History className="size-3.5 shrink-0 text-primary" />
          <span>
            Already in Cipher as{" "}
            <Link href={`/datasets/${before.id}`} className="relative z-10 font-medium text-primary hover:underline">
              {before.name}
            </Link>
            . Going on makes a second copy.
          </span>
        </p>
      )}
    </>
  );
}

/** One thing to process, with a way into it when it is a folder. */
function Choice({
  icon: Icon,
  title,
  path,
  isChosen,
  onChoose,
  onOpen,
}: {
  icon: typeof Folder;
  title: string;
  path: string;
  isChosen: boolean;
  onChoose: () => void;
  onOpen?: () => void;
}) {
  return (
    <div
      data-choice
      className={cn(
        "relative flex items-start gap-4 px-5 transition-colors",
        isChosen ? "bg-primary/10" : "hover:bg-foreground/[0.04]"
      )}
    >
      <label className="flex min-w-0 flex-1 gap-4">
        <span className="flex h-13 shrink-0 items-center">
          <input
            type="radio"
            name="folder"
            checked={isChosen}
            onChange={(event) => {
              const row = event.currentTarget.closest("[data-choice]");
              onChoose();
              setTimeout(() => row?.scrollIntoView({ block: "nearest", behavior: "smooth" }), 100);
            }}
            className="peer sr-only"
          />
          <span
            aria-hidden
            className={cn(
              "flex size-4.5 items-center justify-center rounded-full border transition-colors peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50",
              isChosen ? "border-primary bg-primary" : "border-input dark:bg-input/30"
            )}
          >
            {isChosen && <span className="size-1.5 rounded-full bg-primary-foreground" />}
          </span>
        </span>
        <span className="flex h-13 shrink-0 items-center">
          <Icon className={cn("size-4.5", isChosen ? "text-primary" : "text-muted-foreground")} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex h-13 items-center">
            <span className="truncate text-sm font-medium text-foreground">{title}</span>
          </span>
          {isChosen && (
            <span className="-mt-3 block pb-4">
              <FolderContents path={path} />
            </span>
          )}
        </span>
      </label>
      {onOpen && (
        <span className="flex h-13 shrink-0 items-center">
          <Button variant="ghost" size="sm" className="text-xs text-muted-foreground" onClick={onOpen}>
            Open <ChevronRight className="size-3.5" />
            <span className="sr-only">{title}</span>
          </Button>
        </span>
      )}
    </div>
  );
}

/** The way back up from the open folder to its drive. */
function Breadcrumb({ trail, onOpen }: { trail: DriveFolder[]; onOpen: (trail: DriveFolder[]) => void }) {
  return (
    <nav
      aria-label="Open folder"
      className="flex h-11 min-w-0 items-center gap-1 border-b border-border/60 px-4 text-xs"
    >
      {trail.map((folder, index) => {
        const isOpen = index === trail.length - 1;
        return (
          <Fragment key={folder.path}>
            {index > 0 && <ChevronRight className="size-3.5 shrink-0 text-muted-foreground/60" />}
            <button
              type="button"
              disabled={isOpen}
              aria-current={isOpen ? "location" : undefined}
              onClick={() => onOpen(trail.slice(0, index + 1))}
              className={cn(
                "truncate rounded-md px-1.5 py-1 transition-colors",
                isOpen
                  ? "font-semibold text-foreground"
                  : "text-muted-foreground hover:bg-foreground/5 hover:text-foreground"
              )}
            >
              {folder.name}
            </button>
          </Fragment>
        );
      })}
    </nav>
  );
}

/** Everything in the open folder, or one of the folders in it. */
export function FolderPicker({
  trail,
  chosen,
  onChoose,
  onOpen,
}: {
  trail: DriveFolder[];
  chosen: DriveFolder;
  onChoose: (folder: DriveFolder | null) => void;
  onOpen: (trail: DriveFolder[]) => void;
}) {
  const open = trail[trail.length - 1];
  const { data: listing, isPending, isError, refetch } = useDriveFolder(open.path);
  const scrollRef = useRef<HTMLDivElement>(null);
  const folders = listing?.folders ?? [];
  const rows = useVirtualizer({
    count: folders.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT_PX,
    getItemKey: (index) => folders[index].path,
    overscan: 8,
  });
  const loose = listing?.fileCount ?? 0;

  return (
    <section aria-label="What to process" className={cn(CARD, "@container overflow-hidden")}>
      {trail.length > 1 && <Breadcrumb trail={trail} onOpen={onOpen} />}
      {isError ? (
        <div className="flex flex-col items-center gap-3 py-14 text-center text-sm text-muted-foreground">
          <Unplug className="size-6 text-muted-foreground/50" />
          Can&apos;t open this folder. Is the drive still connected?
          <Button variant="outline" size="sm" onClick={() => refetch()}>
            Try again
          </Button>
        </div>
      ) : (
        <div role="radiogroup" aria-label="What to process">
          <Choice
            icon={trail.length > 1 ? FolderOpen : HardDrive}
            title={`Everything ${trail.length > 1 ? "in" : "on"} ${open.name}`}
            path={open.path}
            isChosen={chosen.path === open.path}
            onChoose={() => onChoose(null)}
          />
          {isPending && <Skeleton className="mx-5 my-4 h-4 w-56" />}
          {folders.length > 0 && (
            <>
              <p className="border-y border-border/60 bg-muted/40 px-5 py-2 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                Or only one folder
              </p>
              <div ref={scrollRef} className="max-h-104 overflow-y-auto [scrollbar-color:var(--border)_transparent]">
                <div className="relative" style={{ height: rows.getTotalSize() }}>
                  {rows.getVirtualItems().map(({ index, start, key }) => {
                    const folder = folders[index];
                    return (
                      <div
                        key={key}
                        ref={rows.measureElement}
                        data-index={index}
                        className="absolute inset-x-0 border-border/40 not-first:border-t"
                        style={{ transform: `translateY(${start}px)` }}
                      >
                        <Choice
                          icon={Folder}
                          title={folder.name}
                          path={folder.path}
                          isChosen={chosen.path === folder.path}
                          onChoose={() => onChoose(folder)}
                          onOpen={() => onOpen([...trail, folder])}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            </>
          )}
          {folders.length > 0 && loose > 0 && (
            <p className="border-t border-border/60 px-5 py-3 text-xs text-muted-foreground">
              {fileCount(loose)} {loose === 1 ? "isn't" : "aren't"} in any of these folders. Choose Everything to
              include {loose === 1 ? "it" : "them"}.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
