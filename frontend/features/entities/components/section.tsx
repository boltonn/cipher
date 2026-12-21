import type { ReactNode } from "react";

/** Shared uppercase section header used across the entity and person dossiers. */
export function Section({
  id,
  title,
  icon,
  action,
  count,
  emptyText,
  children,
}: {
  id?: string;
  title: string;
  icon?: ReactNode;
  action?: ReactNode;
  /** How many there are, shown muted after the title. */
  count?: number;
  /** Set when there is nothing to show: the header line says so (children, e.g. a restricted-evidence note, still render). */
  emptyText?: string;
  children?: ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-20">
      <div className={emptyText ? "flex items-center gap-2" : "mb-3 flex items-center gap-2"}>
        {icon}
        <h2 className="text-[11px] font-semibold uppercase tracking-wide text-foreground">{title}</h2>
        {!!count && <span className="text-[11px] tabular-nums text-muted-foreground">{count.toLocaleString()}</span>}
        {emptyText && <span className="truncate text-[11px] italic text-muted-foreground">{emptyText}</span>}
        {action && <div className="ml-auto">{action}</div>}
      </div>
      {children}
    </section>
  );
}
