"use client";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { entityGlyph } from "@/features/entities/components/entity-type-meta";
import { SELECTOR_TYPE_LABELS } from "@/features/entities/types";
import { cn } from "@/lib/utils";
import { Search } from "lucide-react";
import { useState } from "react";
import type { NameChoice } from "../types";

interface NameChoicesProps {
  choices: NameChoice[];
  /** One group of entity ids per name, in `choices` order (empty groups dropped). */
  onSearch: (entityGroups: string[][]) => void;
}

/** "Who do you mean by …?" -- tick the people, spellings and addresses a typed name should cover. */
export function NameChoices({ choices, onSearch }: NameChoicesProps) {
  const [ticked, setTicked] = useState(() =>
    choices.map((choice) => new Set(choice.options.flatMap((option, index) => (option.isSuggested ? [index] : []))))
  );
  const toggle = (choiceIndex: number, optionIndex: number) =>
    setTicked((previous) =>
      previous.map((set, index) => {
        if (index !== choiceIndex) return set;
        const next = new Set(set);
        if (!next.delete(optionIndex)) next.add(optionIndex);
        return next;
      })
    );
  const toggleAll = (choiceIndex: number, select: boolean) =>
    setTicked((previous) =>
      previous.map((set, index) => (index === choiceIndex ? new Set(select ? choices[index].options.keys() : []) : set))
    );
  const groups = choices
    .map((choice, index) => [...ticked[index]].flatMap((optionIndex) => choice.options[optionIndex].entityIds))
    .filter((group) => group.length > 0);

  return (
    <div className="space-y-3">
      {choices.map((choice, choiceIndex) => {
        const isAllTicked = ticked[choiceIndex].size === choice.options.length;
        return (
          <fieldset key={choice.name} className="space-y-1.5">
            <legend className="text-xs text-muted-foreground">
              Who do you mean by <span className="font-medium text-foreground">“{choice.name}”</span>? Ticked ones are
              searched as the same person.
              {choice.options.length > 1 && (
                <button
                  type="button"
                  onClick={() => toggleAll(choiceIndex, !isAllTicked)}
                  className="ml-2 font-medium text-primary hover:underline"
                >
                  {isAllTicked ? "Clear all" : `Select all ${choice.options.length}`}
                </button>
              )}
            </legend>
            <div className="flex flex-wrap gap-1.5">
              {choice.options.map((option, optionIndex) => {
                const checked = ticked[choiceIndex].has(optionIndex);
                const Icon = entityGlyph(option.entityType, option.selectorType);
                const detail = [option.selectorType && SELECTOR_TYPE_LABELS[option.selectorType], option.detail]
                  .filter(Boolean)
                  .join(" · ");
                return (
                  <label
                    key={option.entityIds.join()}
                    className={cn(
                      "flex h-7 cursor-pointer items-center gap-1.5 rounded-full border px-2.5 text-xs",
                      checked ? "border-annotation/50 bg-annotation/10" : "border-border hover:bg-muted"
                    )}
                  >
                    <Checkbox checked={checked} onCheckedChange={() => toggle(choiceIndex, optionIndex)} />
                    <Icon className="size-3.5 text-muted-foreground" />
                    <span className="max-w-56 truncate text-foreground">{option.displayName}</span>
                    {detail && <span className="text-muted-foreground">· {detail}</span>}
                  </label>
                );
              })}
            </div>
          </fieldset>
        );
      })}
      <Button
        variant="outline"
        size="sm"
        className="h-7 gap-1.5 border-annotation/40 text-xs hover:bg-annotation/10"
        disabled={groups.length === 0}
        onClick={() => onSearch(groups)}
      >
        <Search className="size-3.5 text-annotation" /> Search with the ticked ones
      </Button>
    </div>
  );
}
