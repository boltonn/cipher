"use client";

import { Pagination } from "@/components/pagination";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn, formatCompactNumber } from "@/lib/utils";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { useTranslationReview } from "../api";
import { TranslationEditor } from "./translation-editor";

const PAGE_SIZE = 10;

interface TranslationReviewDialogProps {
  datasetId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** The dataset's machine translations that failed a check, to correct or accept one by one. */
export function TranslationReviewDialog({ datasetId, open, onOpenChange }: TranslationReviewDialogProps) {
  const [page, setPage] = useState(1);
  const { data, isPending, isFetching } = useTranslationReview(datasetId, page, PAGE_SIZE, open);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85vh] flex-col overflow-hidden border-border bg-card sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>Translations to review</DialogTitle>
          <DialogDescription>
            {data
              ? `${formatCompactNumber(data.total)} machine translation${data.total === 1 ? "" : "s"} failed a check. `
              : ""}
            Fix the English or mark it as right; either applies everywhere the passage appears. The most repeated come first.
          </DialogDescription>
        </DialogHeader>
        {isPending && (
          <div className="flex items-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…
          </div>
        )}
        {data && data.total === 0 && (
          <p className="py-8 text-xs text-muted-foreground">Nothing to review.</p>
        )}
        {data && data.total > 0 && (
          <>
            <ul className={cn("flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1", isFetching && "opacity-60")}>
              {data.data.map((item) => (
                <li key={item.translation.id} className="rounded-lg border border-border p-3">
                  {item.chunkCount > 1 && (
                    <p className="mb-2 text-xs text-muted-foreground">
                      Appears in {item.chunkCount.toLocaleString()} places; one correction fixes them all
                    </p>
                  )}
                  <TranslationEditor
                    textSource={item.textSource}
                    sourceLanguage={item.translation.sourceLanguage}
                    translation={item.translation}
                  />
                </li>
              ))}
            </ul>
            <Pagination
              variant="compact"
              showRange
              currentPage={page}
              totalItems={data.total}
              itemsPerPage={PAGE_SIZE}
              isLoading={isFetching}
              onPageChange={setPage}
            />
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
