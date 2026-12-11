"use client";

import { cn } from "@/lib/utils";
import * as React from "react";

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <div className="group/input w-full rounded-lg p-px">
      <textarea
        data-slot="textarea"
        className={cn(
          "flex w-full rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm text-foreground transition duration-400 placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-primary/50 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50 resize-none",
          className
        )}
        autoComplete="off"
        {...props}
      />
    </div>
  );
}

export { Textarea };
