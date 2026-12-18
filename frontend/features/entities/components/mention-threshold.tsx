import { FilterPill } from "@/components/filter-group";
import { NumberStepper } from "@/components/ui/number-stepper";
import { Hash } from "lucide-react";

/** "Mentions ≥ 10": the review lists open on the names with the most evidence; 1 shows every one. */
export function MentionThreshold({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  return (
    <FilterPill
      label="Mentions"
      icon={Hash}
      summary={value > 1 ? `≥ ${value}` : undefined}
      onClear={() => onChange(1)}
      title="Leaves out names seen fewer times; 1 shows every one"
      contentClassName="w-auto"
    >
      <div className="flex items-center gap-2 p-2 text-xs text-muted-foreground">
        At least
        <NumberStepper value={value} onCommit={onChange} min={1} label="minimum mentions" />
        mentions
      </div>
    </FilterPill>
  );
}
