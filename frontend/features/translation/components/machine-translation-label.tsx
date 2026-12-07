import { Languages } from "lucide-react";

/** Marks text as machine translation (AI output, so the annotation colour). */
export function MachineTranslationLabel({ model, from }: { model?: string; from?: string | null }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded border border-annotation/20 bg-annotation/10 px-1.5 py-0.5 text-[11px] font-bold text-annotation"
      title={model ? `Translated by ${model}` : undefined}
    >
      <Languages className="h-2.5 w-2.5" />
      Machine translation{from ? ` from ${from}` : ""}
    </span>
  );
}
