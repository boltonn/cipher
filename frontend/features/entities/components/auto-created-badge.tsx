import { Sparkles } from "lucide-react";

/** Marks an entity the resolver minted and nobody has verified yet (AI annotation color). */
export function AutoCreatedBadge({ title }: { title?: string }) {
  return (
    <span
      className="inline-flex shrink-0 items-center gap-0.5 rounded-full border border-annotation/40 bg-annotation/10 px-1 text-[11px] text-annotation"
      title={title}
    >
      <Sparkles size={9} /> auto-created
    </span>
  );
}
