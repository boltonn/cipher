"use client";

import { SidebarProvider } from "@/components/ui/sidebar";
import { usePathname } from "next/navigation";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";

/** Pages that want the room: search, graphs and single-record pages (`/files/<id>`, `/persons/<id>`, ...). */
const FOCUS_ROUTES = [
  /^\/search(\/|$)/,
  /^\/graph(\/|$)/,
  /^\/(files|emails|persons|entities|organizations|tables)\/(?!resolution-guide)[^/]+/,
];

const DEFAULT_OPEN = { focus: false, browse: true };

function isFocusRoute(pathname: string): boolean {
  return FOCUS_ROUTES.some((route) => route.test(pathname));
}

/**
 * The app's sidebar, collapsed to its icon rail on focus pages and expanded elsewhere. Toggling it sets (and remembers) the
 * choice for that kind of page only, so opening it on a file page keeps it open on the next file page without
 * changing the list pages.
 */
export function AppSidebarProvider({ children }: { children: React.ReactNode }) {
  const isFocus = isFocusRoute(usePathname());
  const [isOpen, setIsOpen] = useLocalStorageState<{ focus: boolean; browse: boolean }>(
    "cipher:sidebar:open",
    DEFAULT_OPEN
  );

  return (
    <SidebarProvider
      className="has-data-[variant=inset]:bg-night"
      open={isFocus ? isOpen.focus : isOpen.browse}
      onOpenChange={(open) => setIsOpen((current) => ({ ...current, [isFocus ? "focus" : "browse"]: open }))}
    >
      {children}
    </SidebarProvider>
  );
}
