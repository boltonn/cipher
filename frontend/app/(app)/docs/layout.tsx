"use client";

import { PageHeader } from "@/components/page-header";
import { NAV, type NavItem } from "@/lib/nav";
import { cn } from "@/lib/utils";
import { ArrowLeft, ArrowRight, HelpCircle } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const DOCS = NAV.help.find((item) => item.url === "/docs")!;
/** Reading order: the overview, then each sub-page as the sidebar lists them. */
const DOCS_PAGES: NavItem[] = [{ ...DOCS, title: "Platform overview" }, ...(DOCS.children ?? [])];
/** Pages sized to the screen on desktop: their own panes scroll, not the page. */
const FITTED_PAGES = ["/docs/schemas"];

/** Header, container and previous / next links for every documentation page (sub-pages nest under Documentation in the sidebar). */
export default function DocsLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const index = Math.max(
    0,
    DOCS_PAGES.findLastIndex((page) => pathname === page.url || pathname.startsWith(`${page.url}/`))
  );
  const page = DOCS_PAGES[index];
  const isFitted = FITTED_PAGES.includes(pathname);
  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Documentation"
        value={page.title}
        icon={<page.icon className="h-3.5 w-3.5 text-primary/80" />}
      />
      <div data-page-scroll className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div className={cn("mx-auto max-w-400 px-6 pb-12 pt-5", isFitted && "lg:flex lg:h-full lg:flex-col lg:pb-6")}>
          {children}
        </div>
      </div>
      {/* h-16 = the sidebar footer, so the two bottom bars line up */}
      <nav aria-label="Documentation pages" className="h-16 shrink-0 border-t border-border">
        <div className="mx-auto grid h-full max-w-400 grid-cols-3 items-center gap-3 px-6 text-sm">
          <div>{index > 0 && <PagerLink page={DOCS_PAGES[index - 1]} direction="previous" />}</div>
          <Link
            href="/faq"
            className="inline-flex items-center justify-self-center gap-1.5 text-xs text-muted-foreground hover:text-primary"
          >
            <HelpCircle size={12} />
            More questions? See the FAQ
          </Link>
          <div className="justify-self-end">
            {index < DOCS_PAGES.length - 1 && <PagerLink page={DOCS_PAGES[index + 1]} direction="next" />}
          </div>
        </div>
      </nav>
    </div>
  );
}

function PagerLink({ page, direction }: { page: NavItem; direction: "previous" | "next" }) {
  const next = direction === "next";
  return (
    <Link
      href={page.url}
      aria-label={`${next ? "Next" : "Previous"}: ${page.title}`}
      className="group inline-flex items-center gap-1.5 text-muted-foreground transition-colors hover:text-primary"
    >
      {!next && <ArrowLeft size={14} className="transition-transform group-hover:-translate-x-0.5" />}
      {page.title}
      {next && <ArrowRight size={14} className="transition-transform group-hover:translate-x-0.5" />}
    </Link>
  );
}
