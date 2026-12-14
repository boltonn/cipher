import { FilterGroup } from "@/components/filter-group";
import { NumberStepper } from "@/features/graph/components/graph-controls";
import { Hash } from "lucide-react";

/** "Mentions at least [− 10 +]": the review lists open on the names with the most evidence; 1 shows every one. */
export function MentionThreshold({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  return (
    <FilterGroup label="Mentions at least" icon={Hash} title="Leaves out names seen fewer times; 1 shows every one">
      <NumberStepper value={value} onCommit={onChange} min={1} label="minimum mentions" />
    </FilterGroup>
  );
}
