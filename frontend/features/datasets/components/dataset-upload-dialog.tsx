"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useUploadDataset } from "@/features/datasets/api";
import { DatasetUploadSchema, type DatasetUploadResult } from "@/features/datasets/types";
import { humanErrorMessage } from "@/lib/api-client";
import { formatBytes } from "@/lib/utils";
import { isAxiosError } from "axios";
import { File as FileIcon, Loader2, Plus, X } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

const FIELD_LABEL = "text-[11px] uppercase tracking-wide text-muted-foreground";

interface DatasetUploadDialogProps {
  /** The files to start with; more can be added in the dialog. */
  files: File[];
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Upload files as a new dataset: you become its first member and their staging is queued for a worker. */
export function DatasetUploadDialog({ files, isOpen, onOpenChange }: DatasetUploadDialogProps) {
  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="border-border bg-card sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="text-xs font-semibold uppercase tracking-wide text-foreground">
            New dataset from files
          </DialogTitle>
          <DialogDescription className="text-xs">
            Unlike a chat attachment, a dataset is searched in full, with its people, places and links found.
          </DialogDescription>
        </DialogHeader>
        <UploadForm key={String(isOpen)} initialFiles={files} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function nameFrom(files: File[]): string {
  const first = files[0]?.name ?? "";
  return first.includes(".") ? first.slice(0, first.lastIndexOf(".")) : first;
}

function UploadForm({ initialFiles, onDone }: { initialFiles: File[]; onDone: () => void }) {
  const [files, setFiles] = useState(initialFiles);
  const [name, setName] = useState(() => nameFrom(initialFiles));
  const [description, setDescription] = useState("");
  const [nameErrors, setNameErrors] = useState<string[]>([]);
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<DatasetUploadResult>();
  const picker = useRef<HTMLInputElement>(null);
  const upload = useUploadDataset(setProgress);

  if (result) {
    return (
      <>
        <Alert variant="success">
          <AlertDescription>
            Stored {result.fileCount} file{result.fileCount === 1 ? "" : "s"} in {result.dataset.name}; staging is
            queued. Pick the analytics to run on its processing page.
          </AlertDescription>
        </Alert>
        <DialogFooter>
          <Button variant="ghost" onClick={onDone} className="text-muted-foreground">
            Done
          </Button>
          <Button asChild>
            <Link href={`/datasets/${result.dataset.id}/processing`}>Open processing page</Link>
          </Button>
        </DialogFooter>
      </>
    );
  }

  const submit = () => {
    const parsed = DatasetUploadSchema.safeParse({ name: name.trim(), description: description.trim() || undefined });
    if (!parsed.success) {
      setNameErrors(parsed.error.flatten().fieldErrors.name ?? []);
      return;
    }
    setNameErrors([]);
    setProgress(0);
    upload.mutate({ ...parsed.data, files }, { onSuccess: setResult });
  };
  const totalBytes = files.reduce((sum, file) => sum + file.size, 0);

  return (
    <>
      <div className="space-y-4">
        <Field data-invalid={nameErrors.length > 0}>
          <FieldLabel htmlFor="upload-dataset-name" className={FIELD_LABEL}>
            Name
          </FieldLabel>
          <Input
            id="upload-dataset-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && submit()}
            aria-invalid={nameErrors.length > 0}
            className="border-border bg-muted/40 text-sm"
          />
          <FieldError errors={nameErrors.map((message) => ({ message }))} />
        </Field>
        <Field>
          <FieldLabel htmlFor="upload-dataset-description" className={FIELD_LABEL}>
            Description
          </FieldLabel>
          <Textarea
            id="upload-dataset-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Where did these files come from?"
            className="min-h-16 border-border bg-muted/40 text-sm"
          />
        </Field>
        <Field>
          <div className="flex items-center justify-between">
            <FieldLabel className={FIELD_LABEL}>
              Files · {files.length} · {formatBytes(totalBytes)}
            </FieldLabel>
            <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs" onClick={() => picker.current?.click()}>
              <Plus className="size-3.5" />
              Add files
            </Button>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              onChange={(event) => {
                const picked = Array.from(event.target.files ?? []);
                setFiles((current) => [...current, ...picked]);
                event.target.value = "";
              }}
            />
          </div>
          <ul className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-border bg-muted/20 p-1.5">
            {files.map((file, index) => (
              <li key={`${file.name}-${index}`} className="flex items-center gap-2 rounded px-1.5 py-1 text-xs">
                <FileIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="min-w-0 flex-1 truncate">{file.name}</span>
                <span className="shrink-0 tabular-nums text-muted-foreground">{formatBytes(file.size)}</span>
                <button
                  type="button"
                  aria-label={`Remove ${file.name}`}
                  onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}
                  className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <X className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        </Field>
        {upload.isError && (
          <Alert variant="destructive">
            <AlertDescription>
              {isAxiosError(upload.error) ? humanErrorMessage(upload.error) : "The upload failed. Try again."}
            </AlertDescription>
          </Alert>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onDone} className="text-muted-foreground">
          Cancel
        </Button>
        <Button onClick={submit} disabled={upload.isPending || files.length === 0} className="gap-2">
          {upload.isPending && <Loader2 size={14} className="animate-spin" />}
          {upload.isPending ? `Uploading ${Math.round(progress * 100)}%` : "Create dataset"}
        </Button>
      </DialogFooter>
    </>
  );
}
