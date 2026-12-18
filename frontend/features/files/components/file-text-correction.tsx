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
import { humanize } from "@/lib/utils";
import { ArrowRight, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useCorrectFileText } from "../api";
import type { CorrectedMention, TextCorrectionSummary } from "../types";

/**
 * Edit a file's OCR text in place (admins). Saving goes through a review: the backend's dry run
 * says which marked names keep their place, which take the corrected spelling and which are
 * gone. Nothing is re-run unless the admin ticks steps to redo.
 */
export function FileTextCorrection({
  fileId,
  text,
  range,
  onDone,
}: {
  fileId: string;
  text: string;
  /** Edit only this `[start, end)` stretch of `text` (code points) -- one OCR block; the rest is kept. */
  range?: [number, number];
  onDone: () => void;
}) {
  const points = Array.from(text);
  const [before, original, after] = range
    ? [points.slice(0, range[0]).join(""), points.slice(range[0], range[1]).join(""), points.slice(range[1]).join("")]
    : ["", text, ""];
  const [draft, setDraft] = useState(original);
  const content = before + draft + after;
  const [review, setReview] = useState<TextCorrectionSummary | null>(null);
  const correct = useCorrectFileText(fileId);
  const isChanged = draft !== original;

  const openReview = () => correct.mutate({ content, dryRun: true }, { onSuccess: setReview });

  const save = (rerun: string[]) =>
    correct.mutate(
      { content, rerun },
      {
        onSuccess: (summary) => {
          toast.success(`Text corrected${summary.fileCount > 1 ? ` on ${summary.fileCount} copies` : ""}`);
          setReview(null);
          onDone();
        },
      }
    );

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border px-3 py-2">
        <p className="text-xs text-muted-foreground">
          Correct what OCR misread. Marked names and search follow your edits.
        </p>
        <div className="flex shrink-0 items-center gap-2">
          <Button variant="outline" size="sm" className="h-7 text-xs" onClick={onDone}>
            Cancel
          </Button>
          <Button size="sm" className="h-7 text-xs" disabled={!isChanged || correct.isPending} onClick={openReview}>
            {correct.isPending && !review && <Loader2 className="h-3 w-3 animate-spin" />}
            Review changes
          </Button>
        </div>
      </div>
      <textarea
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        spellCheck={false}
        autoComplete="off"
        dir="auto"
        aria-label="Extracted text"
        className="min-h-0 flex-1 resize-none bg-transparent p-4 font-mono text-xs leading-relaxed text-foreground outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/50"
      />
      <CorrectionReviewDialog
        summary={review}
        isSaving={correct.isPending}
        onSave={save}
        onClose={() => setReview(null)}
        cancelLabel="Keep editing"
      />
    </div>
  );
}

/**
 * The review before a text correction is saved (an edit, a removed OCR block, an added one): which marked
 * names move, take a new spelling or are lost, and what is redone on the new text. Saving redoes every step
 * that already read the text -- search now, the rest on the next pipeline run -- so nothing is left reading
 * the old text. Opens while `summary` is set.
 */
export function CorrectionReviewDialog({
  summary,
  isSaving,
  onSave,
  onClose,
  title = "Save corrected text?",
  cancelLabel = "Cancel",
  note,
}: {
  summary: TextCorrectionSummary | null;
  isSaving: boolean;
  /** Called with the steps to redo: every one the dry run found already read the text. */
  onSave: (rerun: string[]) => void;
  onClose: () => void;
  title?: string;
  cancelLabel?: string;
  /** Said above the review, e.g. what else saving changes. */
  note?: string;
}) {
  const isRunning = (summary?.running.length ?? 0) > 0;
  return (
    <Dialog open={summary != null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="border-border bg-card sm:max-w-lg">
        {summary && (
          <>
            <DialogHeader>
              <DialogTitle>{title}</DialogTitle>
              {reviewIntro(summary) && (
                <DialogDescription className="text-xs">{reviewIntro(summary)}</DialogDescription>
              )}
            </DialogHeader>
            {note && <p className="text-xs text-foreground">{note}</p>}
            <CorrectionReview summary={summary} />
            <RedoneSteps steps={summary.rerunnable} />
            {isRunning && (
              <Alert variant="destructive">
                <AlertDescription className="text-xs">
                  Can’t save while {summary.running.map(humanize).join(", ")} is running on this file. Try again when it
                  finishes.
                </AlertDescription>
              </Alert>
            )}
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={onClose}>
                {cancelLabel}
              </Button>
              <Button size="sm" disabled={isSaving || isRunning} onClick={() => onSave(summary.rerunnable)}>
                {isSaving && <Loader2 className="h-3 w-3 animate-spin" />}
                Save
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** What saving redoes on the new text: search at once, the other steps that read it on the next pipeline run. */
function RedoneSteps({ steps }: { steps: string[] }) {
  const later = steps.filter((step) => step !== "textEmbedding").map((step) => humanize(step).toLowerCase());
  if (!steps.length) return null;
  return (
    <ul className="space-y-1 text-xs text-muted-foreground">
      {steps.includes("textEmbedding") && <li>Search is updated when you save.</li>}
      {later.length > 0 && <li>Redone on the next pipeline run: {later.join(", ")}.</li>}
    </ul>
  );
}

function reviewIntro(summary: TextCorrectionSummary) {
  const copies =
    summary.fileCount > 1
      ? `This content appears as ${summary.fileCount} files; all of them get the corrected text.`
      : "";
  const kept = summary.keptCount
    ? summary.keptCount === 1
      ? "1 marked name on unchanged text keeps its place."
      : `${summary.keptCount} marked names on unchanged text keep their place.`
    : "";
  return [copies, kept].filter(Boolean).join(" ");
}

/** Same mention on every copy collapses to one row. */
function grouped(mentions: CorrectedMention[]) {
  const rows = new Map<string, CorrectedMention & { count: number }>();
  for (const m of mentions) {
    const key = `${m.label}|${m.surfaceText}|${m.newSurfaceText ?? ""}`;
    const row = rows.get(key);
    if (row) row.count += 1;
    else rows.set(key, { ...m, count: 1 });
  }
  return [...rows.values()];
}

function CorrectionReview({ summary }: { summary: TextCorrectionSummary }) {
  const renamed = grouped(summary.renamed);
  const lost = grouped(summary.lost);
  return (
    <div className="space-y-3 text-xs">
      {renamed.length > 0 && (
        <section className="space-y-1.5">
          <h3 className="font-medium text-foreground">Marked names take the new spelling</h3>
          <ul className="space-y-1">
            {renamed.map((m) => (
              <li key={m.mentionId} className="flex items-center gap-2">
                <span className="text-muted-foreground">{humanize(m.label)}</span>
                <span className="font-mono">{m.surfaceText}</span>
                <ArrowRight size={12} className="text-muted-foreground" />
                <span className="font-mono text-foreground">{m.newSurfaceText}</span>
                {m.count > 1 && <span className="text-muted-foreground">×{m.count}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {lost.length > 0 && (
        <Alert variant="destructive">
          <AlertDescription className="space-y-1.5 text-xs">
            <p>These marked names are no longer in the text and will be removed:</p>
            <ul className="space-y-1">
              {lost.map((m) => (
                <li key={m.mentionId}>
                  <span className="text-muted-foreground">{humanize(m.label)}</span>{" "}
                  <span className="font-mono">{m.surfaceText}</span>
                  {m.count > 1 && <span className="text-muted-foreground"> ×{m.count}</span>}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}
