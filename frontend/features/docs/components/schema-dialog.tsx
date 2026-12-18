"use client";

import { PageError, PageLoading } from "@/components/page-loading";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ArrowRight, Braces } from "lucide-react";
import Link from "next/link";
import { useOpenApi, usePrefetchOpenApi } from "../hooks/use-openapi";
import { displayName } from "../lib/openapi";
import { SchemaDetail } from "./schema-browser";

/** A `{}` button that shows one API model's fields in a dialog, so a reference page never has to leave for it. */
export function SchemaDialog({ name }: { name: string }) {
  const prefetch = usePrefetchOpenApi();
  const label = `${displayName(name)} schema`;
  return (
    <Dialog>
      <Tooltip>
        <TooltipTrigger asChild>
          <DialogTrigger asChild>
            <button
              type="button"
              aria-label={label}
              onPointerEnter={prefetch}
              onFocus={prefetch}
              className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
            >
              <Braces size={14} />
            </button>
          </DialogTrigger>
        </TooltipTrigger>
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
      <DialogContent className="flex max-h-[85vh] flex-col gap-3 border-border bg-card sm:max-w-4xl">
        <DialogTitle className="sr-only">{label}</DialogTitle>
        <div className="min-h-0 overflow-y-auto pr-6">
          <SchemaDialogBody name={name} />
        </div>
        <Link
          href={`/docs/schemas?schema=${name}`}
          className="inline-flex items-center gap-1 self-start text-xs text-primary hover:underline"
        >
          Every schema <ArrowRight size={12} />
        </Link>
      </DialogContent>
    </Dialog>
  );
}

function SchemaDialogBody({ name }: { name: string }) {
  const openApi = useOpenApi();
  if (openApi.isPending) return <PageLoading icon={Braces} label="Loading the schema…" />;
  if (openApi.isError) return <PageError title="Couldn’t load the API schemas" onRetry={() => openApi.refetch()} />;
  return <SchemaDetail document={openApi.data} name={name} />;
}
