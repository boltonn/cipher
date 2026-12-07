"use client";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { languageName } from "@/lib/languages";
import { AlertTriangle, Check, Loader2 } from "lucide-react";
import { useState } from "react";
import { useCorrectTranslation } from "../api";
import { ISSUE_LABELS, type Translation } from "../types";
import { MachineTranslationLabel } from "./machine-translation-label";

interface TranslationEditorProps {
  textSource: string;
  sourceLanguage: string | null;
  translation: Translation;
}

/** A passage's original beside its English, with the checks it failed; save a fix or accept it as it is. */
export function TranslationEditor({ textSource, sourceLanguage, translation }: TranslationEditorProps) {
  const [draft, setDraft] = useState(translation.textTranslated);
  const correct = useCorrectTranslation();
  const changed = draft.trim() !== translation.textTranslated.trim();
  const canAccept = !changed && translation.issues.length > 0;
  return (
    <div className="flex flex-col gap-2 text-xs">
      <div>
        <div className="mb-1 font-medium text-muted-foreground">
          Original{sourceLanguage ? ` (${languageName(sourceLanguage)})` : ""}
        </div>
        <p className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-muted/50 p-2 text-sm" dir="auto">
          {textSource}
        </p>
      </div>
      {translation.issues.map((issue) => (
        <div key={issue} className="flex items-center gap-1.5 text-annotation">
          <AlertTriangle className="h-3 w-3" /> {ISSUE_LABELS[issue]}
        </div>
      ))}
      <div>
        <div className="mb-1 flex items-center justify-between font-medium text-muted-foreground">
          <span>English</span>
          {translation.isCorrected ? (
            <span className="flex items-center gap-1 text-primary">
              <Check className="h-3 w-3" /> Corrected by an analyst
            </span>
          ) : (
            <MachineTranslationLabel model={translation.model} />
          )}
        </div>
        <Textarea value={draft} onChange={(event) => setDraft(event.target.value)} rows={5} className="text-sm" />
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-muted-foreground">A correction applies everywhere this passage appears.</span>
        <Button
          size="sm"
          variant={canAccept ? "outline" : "default"}
          disabled={!(changed || canAccept) || correct.isPending}
          onClick={() => correct.mutate({ id: translation.id, textTranslated: draft.trim() })}
        >
          {correct.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {canAccept ? "Looks right" : "Save correction"}
        </Button>
      </div>
    </div>
  );
}
