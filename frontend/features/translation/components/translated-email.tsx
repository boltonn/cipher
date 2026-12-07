"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import EmailIframe from "@/features/emails/components/email-frame";
import { humanErrorMessage } from "@/lib/api-client";
import { cn } from "@/lib/utils";
import type { AxiosError } from "axios";
import { AlertTriangle, Loader2 } from "lucide-react";
import { useState } from "react";
import { useTranslatedEmail } from "../api";
import { MachineTranslationLabel } from "./machine-translation-label";
import { TranslatedFileText } from "./translated-file-text";

const VIEWS = [
  { value: "rendered", label: "Rendered" },
  { value: "text", label: "Text" },
] as const;

interface TranslatedEmailProps {
  fileId: string;
  /** Scroll the text view to the passage holding this offset. */
  focusOffset?: number;
}

/** An HTML email in English: the rendered body translated in place, or its text passage by passage (to correct). */
export function TranslatedEmail({ fileId, focusOffset }: TranslatedEmailProps) {
  const [view, setView] = useState<"rendered" | "text">(focusOffset === undefined ? "rendered" : "text");
  const { data, isPending, error } = useTranslatedEmail(fileId, view === "rendered");
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted-foreground">
        <MachineTranslationLabel />
        <span>{view === "rendered" ? "The email as sent, its text in English" : "Click a passage to see the original or correct it"}</span>
        <ButtonGroup className="ml-auto shrink-0">
          {VIEWS.map((option) => (
            <Button
              key={option.value}
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={view === option.value}
              onClick={() => setView(option.value)}
              className={cn(
                "h-7 border-border px-2 text-xs",
                view === option.value
                  ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                  : "bg-muted/40 text-muted-foreground hover:text-foreground"
              )}
            >
              {option.label}
            </Button>
          ))}
        </ButtonGroup>
      </div>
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
