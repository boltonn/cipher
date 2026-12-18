import type { ReactNode } from "react";

/** Title and lead paragraph at the top of a documentation sub-page. */
export function DocsIntro({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-8 max-w-3xl">
      <h1 className="text-2xl font-semibold text-foreground">{title}</h1>
      <div className="mt-2 flex flex-col gap-2 text-sm leading-relaxed text-muted-foreground">{children}</div>
    </div>
  );
}
