"use client";

import { Badge } from "@/components/ui/badge";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/** Aliases shown before "+N more". */
const ALIAS_PREVIEW = 4;

/** An entity's other names as chips: the first few, the rest behind "+N more". */
export function AliasChips({ aliases }: { aliases: string[] }) {
  const chip = "h-6 border-border bg-muted/40 px-2 text-xs font-normal text-foreground";
  const rest = aliases.slice(ALIAS_PREVIEW);
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Also known as</span>
      {aliases.slice(0, ALIAS_PREVIEW).map((alias) => (
        <Badge key={alias} variant="outline" className={chip}>
          {alias}
        </Badge>
      ))}
      {rest.length > 0 && (
        <Popover>
          <PopoverTrigger className="h-6 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-muted/60 hover:text-foreground">
            +{rest.length} more
          </PopoverTrigger>
          <PopoverContent align="start" className="w-80">
            <div className="flex flex-wrap gap-1.5">
              {rest.map((alias) => (
                <Badge key={alias} variant="outline" className={chip}>
                  {alias}
                </Badge>
              ))}
            </div>
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
}
