import type { LucideIcon } from "lucide-react";

/** A docs section heading: icon, title and one line on what the section holds; `id` is its anchor. */
export function SectionTitle({
  id,
  icon: Icon,
  title,
  info,
}: {
  id: string;
  icon: LucideIcon;
  title: string;
  info: string;
}) {
  return (
    <div id={id} className="mb-4 scroll-mt-20">
      <h2 className="flex items-center gap-2 text-base font-semibold text-foreground">
        <Icon size={16} className="text-primary" />
        {title}
      </h2>
      <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{info}</p>
    </div>
  );
}
