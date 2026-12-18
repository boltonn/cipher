import { AppSidebar } from "@/components/app-sidebar";
import { QuickSearch } from "@/features/global-search/components/quick-search";
import { PageHeaderProvider } from "@/components/page-header";
import { SidebarInset } from "@/components/ui/sidebar";
import { AppSidebarProvider } from "@/components/app-sidebar-provider";
import { TooltipProvider } from "@/components/ui/tooltip";
import { TitleTooltips } from "@/components/title-tooltips";
import { ReactQueryProvider } from "@/providers/react-query-provider";
import { THEME_INIT_SCRIPT, ThemeProvider } from "@/providers/theme-provider";
import type { Metadata } from "next";
import Script from "next/script";
import { MotionConfig } from "motion/react";
import { AppToaster } from "@/components/app-toaster";
// Fonts are committed in app/fonts (no download, no package): the app builds and runs offline.
import "./fonts/fonts.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Cipher",
  description: "Searching unstructured data made easy.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {/* Applies the stored theme to <html> before first paint (no flash).
            next/script injects it outside React's tree -- a raw <script> here
            is still reconciled on the client and trips React 19's warning. */}
        <Script id="theme-init" strategy="beforeInteractive">
          {THEME_INIT_SCRIPT}
        </Script>
      </head>
      <body className="antialiased bg-background text-foreground overflow-hidden h-screen w-screen flex">
        {/* Background Indigo Glows */}
        <div className="fixed inset-0 z-0 pointer-events-none overflow-hidden">
          {/* Top Left Glow - Using Indigo 600 */}
          <div
            className="absolute top-[-10%] left-[-10%] w-150 h-150 
            rounded-full bg-primary/15 blur-[120px] animate-slow-pulse"
          ></div>

          {/* Bottom Right Glow - Using Indigo 500 */}
          <div
            className="absolute bottom-[-10%] right-[-10%] w-125 h-125 
            rounded-full bg-primary/10 blur-[100px] animate-slow-pulse [animation-delay:2s]"
          ></div>
        </div>

        <MotionConfig reducedMotion="user">
          <ThemeProvider defaultTheme="dark">
            <TooltipProvider>
              <TitleTooltips>
                <ReactQueryProvider>
                  <AppSidebarProvider>
                    <AppSidebar />
                    <QuickSearch />
                    <PageHeaderProvider>
                      <SidebarInset
                        id="main-content"
                        className="h-svh overflow-hidden md:h-[calc(100svh-1rem)] md:ring-1 md:ring-border/60"
                      >
                        {children}
                      </SidebarInset>
                    </PageHeaderProvider>
                  </AppSidebarProvider>
                </ReactQueryProvider>
              </TitleTooltips>
            </TooltipProvider>
            <AppToaster />
          </ThemeProvider>
        </MotionConfig>
      </body>
    </html>
  );
}
