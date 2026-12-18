"use client";

import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { useFile } from "@/features/files/api";
import { FileWorkspace } from "@/features/files/components/file-workspace";
import { ArrowLeft, FileText, Table2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { use } from "react";

/**
 * A file's page: `FileWorkspace` (View / Text beside Details and Comments) under the page header -- the same
 * thing the file viewer dialog shows.
 * `?focus=<char offset>` (a search result, an entity's Sources row) opens Text
 * scrolled to that mention; `?from=` is an optional back link.
 */
export default function FilePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const search = useSearchParams();
  const focusParam = search.get("focus");
  const focusOffset = focusParam != null && focusParam !== "" ? Number(focusParam) : undefined;
  const backHref = search.get("from") ?? undefined;

  const { data: file, isPending, isError, refetch } = useFile(id);

  if (isPending) {
    return <PageLoading icon={FileText} label="Loading file…" onRetry={() => refetch()} />;
  }

  if (isError || !file) {
    return (
      <PageError
        className="mt-24"
        title="Couldn’t load this file"
        body="Its record didn’t come back. This is usually temporary — try again, or head back."
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="mx-auto flex h-full w-full max-w-400 flex-col px-4 pb-6 pt-5 md:px-6">
      <PageHeader
        eyebrow="File"
        icon={<FileText size={10} className="text-primary/50" />}
        value={file.filename}
        actions={
          <div className="flex items-center gap-2">
            {file.filetypeGroup === "table" && (
              <Button asChild variant="outline" size="sm" className="h-8 gap-2 text-xs">
                <Link href={`/tables/${file.sha256}`}>
                  <Table2 size={13} /> Table view
                </Link>
              </Button>
            )}
            {backHref && (
              <Button
                variant="outline"
                size="sm"
                className="h-8 gap-2 text-xs"
                onClick={() => {
                  // Prefer real back nav -- it restores the caller's scroll and
                  // in-memory state (tab, month, filters). Fall back to the
                  // `from` href only when there is no history (deep link / new tab).
                  if (typeof window !== "undefined" && window.history.length > 1) router.back();
                  else router.push(backHref);
                }}
              >
                <ArrowLeft size={13} /> Back
              </Button>
            )}
          </div>
        }
      />

      <FileWorkspace
        file={{ ...file, type: "file" }}
        focusOffset={Number.isFinite(focusOffset) ? focusOffset : undefined}
        className="mt-4 rounded-xl border border-border shadow-xl"
      />
    </div>
  );
}
