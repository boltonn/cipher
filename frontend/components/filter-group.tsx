import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** One labelled filter in a page's filter row (Search, Verify, Resolve). */
export function FilterGroup({
  label,
  icon: Icon,
  title,
  children,
}: {
  label: string;
  icon?: LucideIcon;
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" title={title}>
      <span className="flex items-center gap-1 pr-0.5 text-[11px] font-medium text-muted-foreground/70">
        {Icon && <Icon className="h-3 w-3" />}
        {label}
      </span>
      {children}
    </div>
  );
}

export interface FilterOption<T> {
  value: T;
  label: string;
  Icon?: LucideIcon;
  /** colour for the icon (an entity type's text class) */
  iconClass?: string;
  title?: string;
}

/** A filter's choices as a row of small buttons; the chosen one is tinted (annotation colour for AI/ML choices). */
export function FilterOptions<T>({
  value,
  options,
  onChange,
  tone = "primary",
}: {
  value: T;
  options: FilterOption<T>[];
  onChange: (value: T) => void;
  tone?: "primary" | "annotation";
}) {
  return (
    <div className="flex items-center gap-0.5">
      {options.map((option) => (
        <button
          key={option.label}
          type="button"
          title={option.title}
          onClick={() => onChange(option.value)}
          className={cn(
            "flex h-7 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
            value === option.value
              ? tone === "annotation"
                ? "bg-annotation/10 text-annotation"
                : "bg-primary/10 text-primary"
              : "text-muted-foreground hover:text-foreground"
          )}
        >
          {option.Icon && <option.Icon className={cn("h-3 w-3 shrink-0", option.iconClass)} />}
          {option.label}
        </button>
      ))}
    </div>
  );
}

/** A filter's choices as a compact dropdown (sort orders, longer option lists). */
export function FilterSelect<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: FilterOption<T>[];
  onChange: (value: T) => void;
  /** accessible name of the dropdown */
  label: string;
}) {
  return (
    <Select value={value} onValueChange={(next) => onChange(next as T)}>
      <SelectTrigger size="sm" aria-label={label} className="w-auto gap-1.5 px-2 text-xs font-medium">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value} className="text-xs" title={option.title}>
            <span className="flex items-center gap-2">
              {option.Icon && <option.Icon size={12} className={cn("shrink-0", option.iconClass)} />}
              {option.label}
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
