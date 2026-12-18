"use client";

import { Pagination } from "@/components/pagination";
import { cn } from "@/lib/utils";
import { createContext, use, useMemo, useState } from "react";
import { createPortal } from "react-dom";

/** A page's bottom bar: full panel width, h-16 so it lines up with the sidebar footer. */
export function PageFooterBar({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <div className="h-16 shrink-0 border-t border-border">
      <div className={cn("mx-auto grid h-full max-w-400 grid-cols-[1fr_auto_1fr] items-center gap-3 px-6", className)}>
        {children}
      </div>
    </div>
  );
}

interface PagedFooterProps {
  currentPage: number;
  totalItems: number;
  /** Undefined until the page has measured how many items fit. */
  itemsPerPage: number | undefined;
  onPageChange: (page: number) => void;
  isLoading?: boolean;
  /** Right-hand slot, e.g. a selection count. */
  extra?: React.ReactNode;
}

/** Bottom bar for paged results: the range on the left, the pager in the middle. */
export function PagedFooter({
  currentPage,
  totalItems,
  itemsPerPage,
  onPageChange,
  isLoading,
  extra,
}: PagedFooterProps) {
  const start = itemsPerPage ? (currentPage - 1) * itemsPerPage + 1 : 0;
  const end = itemsPerPage ? Math.min(currentPage * itemsPerPage, totalItems) : 0;
  return (
    <PageFooterBar>
      <span className="text-xs tabular-nums text-muted-foreground">
        {totalItems > 0 && itemsPerPage
          ? `${start.toLocaleString()}–${end.toLocaleString()} of ${totalItems.toLocaleString()}`
          : null}
      </span>
      {itemsPerPage ? (
        <Pagination
          currentPage={currentPage}
          totalItems={totalItems}
          itemsPerPage={itemsPerPage}
          onPageChange={onPageChange}
          isLoading={isLoading}
          siblingCount={2}
          className="border-0 py-0"
        />
      ) : (
        <span />
      )}
      <div className="justify-self-end">{extra}</div>
    </PageFooterBar>
  );
}

const FooterSlotContext = createContext<{ element: HTMLElement | null } | null>(null);

/**
 * A footer bar for lists deeper in the page (a tab's list) to put their pager in. Wrap the page's flex column with
 * it; the slot sits last. Lists check `useFooterSlot()`: inside one they fit the page and portal their footer here,
 * anywhere else (a dialog) they keep their own inline pager.
 */
export function PageFooterSlot({ children }: { children: React.ReactNode }) {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const value = useMemo(() => ({ element }), [element]);
  return (
    <FooterSlotContext value={value}>
      {children}
      <div ref={setElement} className="contents" />
    </FooterSlotContext>
  );
}

export function useFooterSlot() {
  return use(FooterSlotContext);
}

/** Renders `children` in the enclosing `PageFooterSlot`. */
export function FooterSlotPortal({ children }: { children: React.ReactNode }) {
  const slot = useFooterSlot();
  return slot?.element ? createPortal(children, slot.element) : null;
}

/**
 * Floats a bulk-action bar just above the footer bar, out of the layout, so a selection never resizes the region
 * the page size was measured from. Needs a `relative` page root.
 */
export function FloatAboveFooter({ children }: { children: React.ReactNode }) {
  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-20 z-20 flex justify-center px-6 *:pointer-events-auto">
      {children}
    </div>
  );
}
