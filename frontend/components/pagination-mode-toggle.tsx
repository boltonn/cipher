"use client";

import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";
import { PaginationModeType } from "@/types/common";
import { BookOpen, Infinity as InfinityIcon } from "lucide-react";

interface PaginationModeToggleProps {
  mode: PaginationModeType;
  onToggle: () => void;
  /** Text/hover accent color class, e.g. "hover:text-primary" or "hover:text-annotation". */
  accentClassName?: string;
  className?: string;
}

const MODES = [
  { mode: "infinite", label: "Infinite scroll", Icon: InfinityIcon },
  { mode: "normal", label: "Pages", Icon: BookOpen },
] as const;

/** Infinite scroll / pages switch for list and gallery pages, styled like the card / table view switch. */
export function PaginationModeToggle({
  mode,
  onToggle,
  accentClassName = "hover:text-primary",
  className,
}: PaginationModeToggleProps) {
  return (
    <ButtonGroup className={className}>
      {MODES.map(({ mode: option, label, Icon }) => (
        <Button
          key={option}
          variant="outline"
          size="icon"
          onClick={() => mode !== option && onToggle()}
          aria-label={label}
          title={label}
          aria-pressed={mode === option}
          className={cn(
            "h-9 w-9 border-border bg-muted/40",
            mode === option
              ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
              : cn("text-muted-foreground", accentClassName)
          )}
        >
          <Icon size={14} />
        </Button>
      ))}
    </ButtonGroup>
  );
}
