"use client";

import { Toaster } from "sonner";

import { useTheme } from "@/providers/theme-provider";

/** App-wide toasts, following the resolved light/dark theme. */
export function AppToaster() {
  const { resolvedTheme } = useTheme();
  return <Toaster theme={resolvedTheme} richColors closeButton />;
}
