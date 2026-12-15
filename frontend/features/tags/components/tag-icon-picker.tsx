"use client";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { useState } from "react";
import { TAG_ICONS, TagIcon } from "../tag-icons";

/** A button showing a tag's icon that opens a grid of icons to pick from (or none). */
export function TagIconPicker({
  value,
  onChange,
  suggested,
  label = "Icon",
  className,
  disabled,
}: {
  value: string | null;
  onChange: (icon: string | null) => void;
  /** An icon to point out in the grid (e.g. one suggested from the tag's words). */
  suggested?: string | null;
  label?: string;
  className?: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const pick = (icon: string | null) => {
    onChange(icon);
    setOpen(false);
  };
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          aria-label={`${label}: ${value ?? "none"}`}
          title={value ? "Change icon" : "Choose an icon"}
          disabled={disabled}
          className={cn(!value && "text-muted-foreground", className)}
        >
          <TagIcon icon={value} className="size-4" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-2" align="start">
        <div className="grid grid-cols-8 gap-1" role="listbox" aria-label={label}>
          {Object.keys(TAG_ICONS).map((name) => (
            <button
              key={name}
              type="button"
              role="option"
              aria-selected={value === name}
              aria-label={name.replaceAll("-", " ")}
              onClick={() => pick(name)}
              {...(value === name ? { "data-selected-chip": "" } : {})}
              className={cn(
                "flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground",
                value === name && "bg-primary/15 text-primary",
                suggested === name && value !== name && "text-foreground ring-1 ring-primary/60"
              )}
              title={suggested === name && value !== name ? "Suggested" : undefined}
            >
              <TagIcon icon={name} className="size-4" />
            </button>
          ))}
        </div>
        {value && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => pick(null)}
            className="mt-1 w-full text-xs text-muted-foreground"
          >
            No icon
          </Button>
        )}
      </PopoverContent>
    </Popover>
  );
}
