"use client";

import { Button } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useDriveFolder, useStartActions } from "@/features/start/hooks/use-start";
import { ArrowUp, ChevronRight, Folder, HardDrive, Loader2, Usb } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

interface Choice {
  /** The open folder; undefined at the list of drives. */
  path?: string;
  /** The dataset's name once typed; the folder's until then. */
  name?: string;
}

/** Walk the plugged-in drives and begin with the open folder. */
export function FolderPicker({ isDisabled }: { isDisabled: boolean }) {
  const router = useRouter();
  const [choice, setChoice] = useState<Choice>({});
  const { data: listing, isPending, isError, refetch } = useDriveFolder(choice.path);
  const { begin } = useStartActions();
  const isAtDrives = !choice.path;
  const FolderIcon = isAtDrives ? HardDrive : Folder;
  const name = (choice.name ?? listing?.name ?? "").trim();

  const start = () => {
    if (!listing) return;
    begin.mutate({ name, path: listing.path }, { onSuccess: (dataset) => router.push(`/start/${dataset.id}`) });
  };

  return (
    <section className="rounded-2xl border border-border bg-muted/40">
      <div className="flex items-center gap-2 border-b border-border px-5 py-3">
        <Button
          variant="ghost"
          size="icon"
          className="size-7"
          aria-label="Up one folder"
          disabled={isAtDrives}
          onClick={() => setChoice({ path: listing?.parent ?? undefined })}
        >
          <ArrowUp size={14} />
        </Button>
        <h2 className="truncate text-sm font-medium text-foreground" title={choice.path}>
          {isAtDrives ? "Plugged-in drives" : (listing?.name ?? "…")}
        </h2>
      </div>

      <div className="h-72 overflow-y-auto p-2">
        {isPending ? (
          <p className="flex items-center gap-2 p-3 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" /> Opening…
          </p>
        ) : isError ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <p className="text-sm text-muted-foreground">Can&apos;t open this folder. Is the drive still plugged in?</p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => refetch()}>
                Try again
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setChoice({})}>
                Back to drives
              </Button>
            </div>
          </div>
        ) : listing.folders.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-muted-foreground">
            {isAtDrives ? <Usb className="size-6" /> : <Folder className="size-6" />}
            <p className="text-sm">
              {isAtDrives ? "Plug in the drive with your files. It appears here by itself." : "No folders inside."}
            </p>
          </div>
        ) : (
          <ul>
            {listing.folders.map((folder) => (
              <li key={folder.path}>
                <button
                  type="button"
                  onClick={() => setChoice({ path: folder.path })}
                  className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-foreground hover:bg-primary/10"
                >
                  <FolderIcon className="size-4 shrink-0 text-primary" />
                  <span className="truncate">{folder.name}</span>
                  <ChevronRight className="ml-auto size-3.5 shrink-0 text-muted-foreground" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {!isAtDrives && listing && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            start();
          }}
          className="flex flex-wrap items-end justify-between gap-4 border-t border-border px-5 py-4"
        >
          <Field className="w-72">
            <FieldLabel htmlFor="dataset-name" className="text-xs text-muted-foreground">
              Name
            </FieldLabel>
            <Input
              id="dataset-name"
              value={choice.name ?? listing.name}
              onChange={(event) => setChoice({ ...choice, name: event.target.value })}
              maxLength={255}
              autoComplete="off"
              className="border-border bg-muted/40"
            />
          </Field>
          <div className="flex items-center gap-4">
            <p className="text-xs text-muted-foreground">
              {listing.fileCount.toLocaleString()} {listing.fileCount === 1 ? "file" : "files"} here
              {listing.folders.length > 0 && ", plus everything in its folders"}
            </p>
            <Button type="submit" disabled={isDisabled || !name || begin.isPending}>
              {begin.isPending && <Loader2 className="animate-spin" />}
              Use this folder
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
