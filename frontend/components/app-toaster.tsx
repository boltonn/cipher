"use client";

import { usePathname } from "next/navigation";
import { Toaster } from "sonner";

import { useTheme } from "@/providers/theme-provider";

/** App-wide toasts, following the resolved light/dark theme. Pages with their main button bottom right have them in the middle. */
export function AppToaster() {
  const { resolvedTheme } = useTheme();
  const hasButtonBelow = /^\/($|datasets\/new$|datasets\/[^/]+\/analytics$)/.test(usePathname());
  return (
    <Toaster
      theme={resolvedTheme}
      position={hasButtonBelow ? "bottom-center" : "bottom-right"}
      richColors
      closeButton
      style={{ fontFamily: "inherit" }}
    />
  );
}
