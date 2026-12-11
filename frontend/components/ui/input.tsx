// Input component extends from shadcnui - https://ui.shadcn.com/docs/components/input
"use client";
import { cn } from "@/lib/utils";
import * as React from "react";

export type InputProps = React.InputHTMLAttributes<HTMLInputElement>;

const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, type, ...props }, ref) => {
    return (
      <div className="group/input rounded-lg p-px">
        <input
          type={type}
          className={cn(
            `flex h-10 w-full rounded-lg border border-border bg-muted/40 px-3 py-2
            text-sm text-foreground transition duration-400 file:border-0 file:bg-transparent
            file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-primary/50
            focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50`,
            className
          )}
          ref={ref}
          autoComplete="off"
          {...props}
        />
      </div>
    );
  }
);
Input.displayName = "Input";

export { Input };
