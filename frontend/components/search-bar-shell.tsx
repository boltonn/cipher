"use client";

import { cn } from "@/lib/utils";
import { Loader2 } from "lucide-react";

export type SearchBarAccent = "indigo" | "annotation";

const ACTIVE_CLASSES: Record<SearchBarAccent, string> = {
  indigo: "bg-primary/5 border-primary/50 ring-1 ring-primary/20",
  annotation: "bg-annotation/5 border-annotation/50 ring-1 ring-annotation/20",
};

const SPINNER_CLASSES: Record<SearchBarAccent, string> = {
  indigo: "text-primary",
  annotation: "text-annotation",
};

interface SearchBarShellProps {
  /** Loading, dragging, or otherwise "hot" -- swaps the icon for a spinner and shows the glow border. */
  isActive?: boolean;
  accent?: SearchBarAccent;
  icon: React.ReactNode;
  /** Control placed before the search icon (e.g. a type filter), set off by a divider. */
  leading?: React.ReactNode;
  children: React.ReactNode;
  onDragOver?: React.DragEventHandler<HTMLDivElement>;
  onDragLeave?: React.DragEventHandler<HTMLDivElement>;
  onDrop?: React.DragEventHandler<HTMLDivElement>;
  /** `lg` for a page that is only a search box. */
  size?: "default" | "lg";
  className?: string;
}

/**
 * Shared compact (h-10, matches form `Input`) shell for every search bar in the app (Images, Faces,
 * Persons, Datasets). Bakes in the "active" state (loading/dragging) -- previously each page
 * hand-rolled this container and gradually diverged in padding, radius, and shadow.
 */
export function SearchBarShell({
  isActive,
  accent = "indigo",
  icon,
  leading,
  children,
  onDragOver,
  onDragLeave,
  onDrop,
  size = "default",
  className,
}: SearchBarShellProps) {
  return (
    <div
      className={cn("group w-full rounded-lg p-px", className)}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <div
        data-slot="search-bar"
        className={cn(
          "relative flex items-center gap-1 w-full rounded-lg border px-3 transition-colors duration-300",
          size === "lg" ? "h-13" : "h-10",
          isActive ? ACTIVE_CLASSES[accent] : "bg-muted/40 border-border group-hover:border-foreground/20"
        )}
      >
        {leading && (
          <div className="-ml-2 mr-1 flex shrink-0 items-center border-r border-border/50 pr-1">{leading}</div>
        )}
        <div className="flex items-center justify-center text-muted-foreground [&_svg]:size-4">
          {isActive ? <Loader2 className={cn("animate-spin", SPINNER_CLASSES[accent])} /> : icon}
        </div>
        {children}
      </div>
    </div>
  );
}
