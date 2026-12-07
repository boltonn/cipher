"use client";

import { formatCompactNumber } from "@/lib/utils";
import { useTranslationReview } from "../api";

/** "· N to review" on the Translation pipeline row, when some translations failed a check. */
export function TranslationReviewLink({ datasetId, onOpen }: { datasetId: string; onOpen: () => void }) {
  const { data } = useTranslationReview(datasetId, 1, 1);
  if (!data?.total) return null;
  return (
    <button type="button" onClick={onOpen} className="text-annotation underline-offset-2 hover:underline">
      · {formatCompactNumber(data.total)} to review
    </button>
  );
}
