"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { Ban, Check, ChevronsUpDown, Tag, X } from "lucide-react";
import { useState } from "react";
import { useTagDefinitions } from "../hooks/use-tag-definitions";
import { useTagNames } from "../hooks/use-tag-names";
import {
  tagFilterEntries,
  tagFilterState,
  toggledTagFilterState,
  withoutTagFilters,
  withTagFilterState,
} from "../tag-filter";
import { TagIcon, tagIconLookup } from "../tag-icons";
import type { TagFilterState, TagFilterValue, TagTargetType } from "../types";

const VERIFIED: { value: boolean | undefined; label: string; hint: string }[] = [
  { value: undefined, label: "Any", hint: "An analyst's label or a model's prediction" },
  { value: true, label: "Verified", hint: "Only what an analyst labelled, yes or no" },
  { value: false, label: "Unverified", hint: "Only a model's predictions nobody has checked, most confident first" },
];

interface TagFilterComboboxProps {
  value: TagFilterValue;
  onChange: (value: TagFilterValue) => void;
  targetType?: TagTargetType;
  /** The tags to offer, most relevant first; omitted: every tag in use on `targetType`. */
  options?: string[];
  /** Offer the Any / Verified / Unverified switch (the search behind it must take `isVerified`). */
  showVerified?: boolean;
  className?: string;
}

/**
 * Multi-select tag filter: click a tag to require it, its ⊘ to exclude it (click again to turn either off).
 * The list keeps its order; chips below flip a tag between "is" and "is not" and Clear drops them all.
 */
export function TagFilterCombobox({
  value,
  onChange,
  targetType = "content",
  options: given,
  showVerified = false,
  className,
}: TagFilterComboboxProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const { data: inUse = [] } = useTagNames(targetType, { enabled: !given });
  const names = given ?? inUse;
  const { data: definitions = [] } = useTagDefinitions(targetType);
  const iconOf = tagIconLookup(definitions);
  const entries = tagFilterEntries(value);
  const draft = query.trim();
  const options = [...names, ...entries.map((entry) => entry.tag).filter((tag) => !names.includes(tag))];

  const set = (tag: string, clicked: TagFilterState) =>
    onChange(withTagFilterState(value, tag, toggledTagFilterState(tagFilterState(value, tag), clicked)));
  const clear = () => onChange(withoutTagFilters(value));
  const summary = `${entries.length} tag filter${entries.length === 1 ? "" : "s"}`;

  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={open}
            className="h-9 w-full justify-between border-border bg-muted/40 text-xs hover:bg-muted/60"
          >
            <span className="flex items-center gap-2 truncate text-muted-foreground">
              <Tag size={14} className="shrink-0" />
              {entries.length > 0 ? `${summary}${verifiedSuffix(value.isVerified)}` : "Filter by tag..."}
            </span>
            <ChevronsUpDown className="ml-2 h-3 w-3 shrink-0 text-muted-foreground" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-80 border-border bg-popover p-0">
          <Command>
            <CommandInput placeholder="Search tags..." value={query} onValueChange={setQuery} className="text-xs" />
            <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-1.5 text-[11px] text-muted-foreground">
              <span>Click a tag to include it, ⊘ to exclude</span>
              {entries.length > 0 && (
                <button type="button" onClick={clear} className="font-medium text-primary hover:underline">
                  Clear
                </button>
              )}
            </div>
            <CommandList>
              <CommandEmpty className="py-4 text-center text-xs text-muted-foreground">No tags found</CommandEmpty>
              <CommandGroup>
                {draft && !options.includes(draft) && (
                  <CommandItem value={draft} onSelect={() => set(draft, "positive")} className="gap-2 text-xs">
                    <Tag className="h-3 w-3 shrink-0 opacity-60" />
                    Filter “{draft}”
                  </CommandItem>
                )}
                {options.map((tag) => (
                  <TagFilterOption
                    key={tag}
                    tag={tag}
                    icon={iconOf(tag)}
                    state={tagFilterState(value, tag)}
                    onSet={(clicked) => set(tag, clicked)}
                  />
                ))}
              </CommandGroup>
            </CommandList>
            {showVerified && (
              <div className="flex items-center justify-between gap-2 border-t border-border px-3 py-2">
                <span className="text-[11px] text-muted-foreground">Verified</span>
                <ButtonGroup>
                  {VERIFIED.map((option) => (
                    <Button
                      key={option.label}
                      type="button"
                      size="xs"
                      variant="outline"
                      title={option.hint}
                      aria-pressed={value.isVerified === option.value}
                      onClick={() => onChange({ ...value, isVerified: option.value })}
                      {...(value.isVerified === option.value ? { "data-selected-chip": "" } : {})}
                      className={cn("text-[11px]", value.isVerified === option.value && "bg-primary/15 text-primary")}
                    >
                      {option.label}
                    </Button>
                  ))}
                </ButtonGroup>
              </div>
            )}
          </Command>
        </PopoverContent>
      </Popover>

      {entries.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {entries.map(({ tag, state }) => (
            <TagFilterChip
              key={tag}
              tag={tag}
              icon={iconOf(tag)}
              state={state}
              onFlip={() => onChange(withTagFilterState(value, tag, state === "positive" ? "negative" : "positive"))}
              onRemove={() => onChange(withTagFilterState(value, tag, undefined))}
            />
          ))}
          <button type="button" onClick={clear} className="text-[11px] font-medium text-primary hover:underline">
            Clear all
          </button>
        </div>
      )}
    </div>
  );
}

function verifiedSuffix(isVerified: boolean | undefined): string {
  if (isVerified === undefined) return " · verified or predicted";
  return isVerified ? " · verified" : " · predicted";
}

function TagFilterOption({
  tag,
  icon,
  state,
  onSet,
}: {
  tag: string;
  icon: string | null;
  state: TagFilterState | undefined;
  onSet: (clicked: TagFilterState) => void;
}) {
  return (
    <CommandItem value={tag} onSelect={() => onSet("positive")} className="gap-2 text-xs">
      <TagIcon icon={icon} className="text-muted-foreground" />
      <span className={cn("flex-1 truncate", state === "negative" && "text-destructive line-through")}>{tag}</span>
      <StateButton
        label={`Include ${tag}`}
        isOn={state === "positive"}
        onClick={() => onSet("positive")}
        className="data-[on=true]:border-primary data-[on=true]:bg-primary data-[on=true]:text-primary-foreground"
      >
        <Check className="size-3" />
      </StateButton>
      <StateButton
        label={`Exclude ${tag}`}
        isOn={state === "negative"}
        onClick={() => onSet("negative")}
        className="data-[on=true]:border-destructive data-[on=true]:bg-destructive data-[on=true]:text-white"
      >
        <Ban className="size-3" />
      </StateButton>
    </CommandItem>
  );
}

/** A small on/off square inside a list row; its click doesn't also select the row. */
function StateButton({
  label,
  isOn,
  onClick,
  className,
  children,
}: {
  label: string;
  isOn: boolean;
  onClick: () => void;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={isOn}
      data-on={isOn}
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className={cn(
        "flex size-5 shrink-0 items-center justify-center rounded border border-border text-muted-foreground hover:text-foreground",
        className
      )}
    >
      {children}
    </button>
  );
}

function TagFilterChip({
  tag,
  icon,
  state,
  onFlip,
  onRemove,
}: {
  tag: string;
  icon: string | null;
  state: TagFilterState;
  onFlip: () => void;
  onRemove: () => void;
}) {
  const isNegative = state === "negative";
  return (
    <Badge
      className={cn(
        "h-6 gap-1 border pr-1 text-[11px] font-medium",
        isNegative
          ? "border-destructive/30 bg-destructive/15 text-destructive"
          : "border-primary/30 bg-primary/15 text-primary"
      )}
    >
      <button
        type="button"
        onClick={onFlip}
        className="flex items-center gap-1"
        title={isNegative ? "Click to require this tag instead" : "Click to exclude this tag instead"}
      >
        {isNegative ? <Ban size={11} /> : <TagIcon icon={icon} className="size-[11px]" />}
        {isNegative ? `not ${tag}` : tag}
      </button>
      <button
        type="button"
        onClick={onRemove}
        className="ml-0.5 opacity-70 hover:opacity-100"
        aria-label={`Remove ${tag} filter`}
      >
        <X size={11} />
      </button>
    </Badge>
  );
}
