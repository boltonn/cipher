"use client";

import { Button } from "@/components/ui/button";
import { Check, CheckCheck } from "lucide-react";
import { useFileText, useSetMentionsChecked } from "../api";

/** Marks every highlight in a file's text as right (after any fixes), so retraining can use the text; click again to undo. */
export function MentionsCheckedButton({ fileId }: { fileId: string }) {
  const { data: fileText } = useFileText(fileId);
  const setMentionsChecked = useSetMentionsChecked(fileId);
  if (!fileText) return null;
  const isMentionsChecked = !!fileText.dateMentionsChecked;
  return (
    <Button
      variant={isMentionsChecked ? "secondary" : "outline"}
      size="sm"
      className="h-7 gap-1.5 text-xs"
      disabled={setMentionsChecked.isPending}
      title={
        isMentionsChecked
          ? "Every name, organization, place and address here is marked right; click to undo"
          : "Mark every highlight here as right (after fixing any), so retraining can use this text"
      }
      onClick={() => setMentionsChecked.mutate(!isMentionsChecked)}
    >
      {isMentionsChecked ? <CheckCheck size={12} /> : <Check size={12} />}
      {isMentionsChecked ? "Mentions checked" : "Mark mentions checked"}
    </Button>
  );
}
