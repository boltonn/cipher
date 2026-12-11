"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import EmailIframe from "@/features/emails/components/email-frame";
import { humanErrorMessage } from "@/lib/api-client";
import type { AxiosError } from "axios";
import { AlertTriangle, Loader2 } from "lucide-react";
import { useTranslatedEmail } from "../api";
import { MachineTranslationLabel } from "./machine-translation-label";
import { TranslatedFileText } from "./translated-file-text";

interface TranslatedEmailProps {
  fileId: string;
  /** `preview`: the email as sent with its text in English; `text`: passage by passage, to correct. */
  view: "preview" | "text";
  /** Scroll the text view to the passage holding this offset. */
  focusOffset?: number;
}

/** An HTML email in English: the rendered body translated in place, or its text passage by passage (to correct). */
export function TranslatedEmail({ fileId, view, focusOffset }: TranslatedEmailProps) {
  const { data, isPending, error } = useTranslatedEmail(fileId, view === "preview");
  return (
    <div className="flex h-full min-h-0 flex-col">
      {view === "preview" && (
        <div className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted-foreground">
          <MachineTranslationLabel />
          <span>The email as sent, its text in English</span>
        </div>
      )}
      {view === "text" || (data && !data.html) ? (
        <div className="min-h-0 flex-1 overflow-auto">
          <TranslatedFileText fileId={fileId} filetype="eml" focusOffset={focusOffset} />
        </div>
      ) : isPending ? (
        <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Translating…
        </div>
      ) : error ? (
        <Alert variant="destructive" className="m-4 w-auto">
          <AlertTriangle className="h-4 w-4" />
          <AlertDescription>{humanErrorMessage(error as AxiosError)}</AlertDescription>
        </Alert>
      ) : (
        <div className="min-h-0 flex-1">
          <EmailIframe body={data?.html ?? ""} />
        </div>
      )}
    </div>
  );
}
