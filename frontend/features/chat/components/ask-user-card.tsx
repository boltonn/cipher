"use client";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { ExternalLink, MessageCircleQuestion } from "lucide-react";
import { useState } from "react";

/** One thing to pick, e.g. one of several people with the same name (backend `AskChoice`). */
export interface AskChoice {
  label: string;
  detail?: string | null;
  id?: string | null;
  /** The record's page, so the analyst can check it in a new tab before picking. */
  href?: string | null;
}

export interface AskUserInput {
  question?: string;
  options?: (AskChoice | string)[];
  multiple?: boolean;
}

/** What goes back to the agent: the picked labels (or typed text) and the picked options' ids. */
export interface AskUserAnswer {
  answer: string;
  ids?: string[];
}

interface AskUserCardProps {
  input: AskUserInput | undefined;
  /** The answer once given; the card then shows it instead of the choices. */
  answer?: AskUserAnswer | null;
  onAnswer: (answer: AskUserAnswer) => void;
}

function asChoice(option: AskChoice | string): AskChoice {
  return typeof option === "string" ? { label: option } : option;
}

function answerFor(choices: AskChoice[]): AskUserAnswer {
  const ids = choices.flatMap((choice) => (choice.id ? [choice.id] : []));
  return { answer: choices.map((choice) => choice.label).join("; "), ids: ids.length ? ids : undefined };
}

/**
 * The agent's `ask_user` question. Plain options (next steps) answer in one click; options carrying
 * an id (people, files) show their detail line, and with `multiple` the analyst ticks several.
 * There's always room to write something else.
 */
export function AskUserCard({ input, answer, onAnswer }: AskUserCardProps) {
  const [other, setOther] = useState("");
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const choices = (input?.options ?? []).map(asChoice);
  const detailed = choices.some((choice) => choice.detail || choice.id);
  const multiple = !!input?.multiple;
  const submitOther = () => other.trim() && onAnswer({ answer: other.trim() });
  const toggle = (index: number) =>
    setPicked((current) => {
      const next = new Set(current);
      if (!next.delete(index)) next.add(index);
      return next;
    });

  return (
    <div className="rounded-lg border border-border bg-muted/40 p-3 text-sm">
      <p className="flex items-start gap-2 font-medium text-foreground">
        <MessageCircleQuestion className="mt-0.5 size-4 shrink-0 text-primary" />
        {input?.question ?? "The assistant has a question"}
      </p>
      {answer ? (
        <p className="mt-2 pl-6 text-muted-foreground">
          You chose: <span className="text-foreground">{answer.answer}</span>
        </p>
      ) : (
        <div className="mt-3 space-y-2 pl-6">
          {detailed ? (
            <div className="space-y-1.5">
              {choices.map((choice, index) => (
                <div key={`${choice.id ?? choice.label}-${index}`} className="flex items-stretch gap-1.5">
                  {multiple ? (
                    <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5 rounded-md border border-border bg-background px-3 py-2 hover:bg-accent has-data-checked:border-primary">
                      <Checkbox checked={picked.has(index)} onCheckedChange={() => toggle(index)} className="mt-0.5" />
                      <ChoiceText choice={choice} />
                    </label>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onAnswer(answerFor([choice]))}
                      className="flex min-w-0 flex-1 items-start rounded-md border border-border bg-background px-3 py-2 text-left hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                    >
                      <ChoiceText choice={choice} />
                    </button>
                  )}
                  {choice.href && (
                    <a
                      href={choice.href}
                      target="_blank"
                      rel="noreferrer"
                      aria-label={`Open ${choice.label} in a new tab`}
                      title="Open in a new tab"
                      className="flex w-8 shrink-0 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                    >
                      <ExternalLink className="size-3.5" />
                    </a>
                  )}
                </div>
              ))}
              {multiple && (
                <Button
                  size="sm"
                  disabled={picked.size === 0}
                  onClick={() => onAnswer(answerFor(choices.filter((_, index) => picked.has(index))))}
                >
                  {picked.size > 1 ? `Answer with these ${picked.size}` : "Answer"}
                </Button>
              )}
            </div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {choices.map((choice, index) => (
                <Button
                  key={`${choice.label}-${index}`}
                  size="sm"
                  variant="outline"
                  onClick={() => onAnswer(answerFor([choice]))}
                  className="h-auto max-w-full whitespace-normal py-1.5 text-left"
                >
                  {choice.label}
                </Button>
              ))}
            </div>
          )}
          <div className="flex gap-1.5">
            <Input
              value={other}
              onChange={(event) => setOther(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && submitOther()}
              placeholder="Something else…"
              autoComplete="off"
              className="h-8 text-sm"
            />
            <Button size="sm" variant="secondary" onClick={submitOther} disabled={!other.trim()}>
              Answer
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

function ChoiceText({ choice }: { choice: AskChoice }) {
  return (
    <span className="min-w-0">
      <span className="block font-medium text-foreground">{choice.label}</span>
      {choice.detail && <span className="block truncate text-xs text-muted-foreground">{choice.detail}</span>}
    </span>
  );
}
