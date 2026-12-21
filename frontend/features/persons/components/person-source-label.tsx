import { useOntology } from "@/features/entities/hooks/use-entities";
import type { EntitySource } from "@/features/entities/types";
import type { Person } from "@/features/persons/types";
import { cn } from "@/lib/utils";
import { Import, ScanFace, ScanText, UserRoundPen, type LucideIcon } from "lucide-react";

/** An icon per origin; the label and whether a model made it come from the ontology. */
const ICONS: Record<EntitySource, LucideIcon> = {
  extraction: ScanText,
  faceClustering: ScanFace,
  manual: UserRoundPen,
  import: Import,
};

/**
 * Where an unverified person came from. Renders nothing once verified: an analyst has settled
 * the record, and after merges it holds evidence from several origins anyway.
 */
export function PersonSourceLabel({
  person,
  className,
}: {
  person: Pick<Person, "isVerified" | "source">;
  className?: string;
}) {
  const { data: ontology } = useOntology();
  const source = ontology?.entitySources.find((item) => item.source === person.source);
  if (person.isVerified || !source) return null;
  const Icon = ICONS[person.source];
  return (
    <span
      title={source.description}
      className={cn(
        "inline-flex shrink-0 items-center gap-1 text-[11px]",
        source.isModelOutput ? "text-annotation" : "text-muted-foreground",
        className
      )}
    >
      <Icon size={12} />
      {source.label}
    </span>
  );
}
