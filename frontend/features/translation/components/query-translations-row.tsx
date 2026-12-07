"use client";

import { humanErrorMessage } from "@/lib/api-client";
import { languageName } from "@/lib/languages";
import type { AxiosError } from "axios";
import { Languages, Loader2 } from "lucide-react";
import type { QueryTranslation } from "../types";

interface QueryTranslationsRowProps {
  data?: QueryTranslation[];
  isPending: boolean;
  error: Error | null;
}

/** "Also searching: договор (Russian), قرارداد (Persian)" -- the machine-translated words keyword search used. */
export function QueryTranslationsRow({ data, isPending, error }: QueryTranslationsRowProps) {
  if (isPending) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" /> Translating the query…
      </p>
    );
  }
  if (error) {
    return (
      <p className="text-xs text-muted-foreground">
        Searching the words as typed only: {humanErrorMessage(error as AxiosError)}
      </p>
    );
  }
  if (!data?.length) {
    return <p className="text-xs text-muted-foreground">No other languages in these datasets.</p>;
  }
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-annotation" title="Machine translation">
      <Languages className="h-3 w-3" />
      Also searching:
      {data.map((translation) => (
        <span key={translation.language}>
          <span dir="auto" className="font-medium">
            {translation.text}
          </span>{" "}
          <span className="text-annotation/70">({languageName(translation.language)})</span>
        </span>
      ))}
    </p>
  );
}
