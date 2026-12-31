"use client";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { FiletypeRegistry } from "@/features/docs/components/filetype-registry";
import { FiletypingSteps } from "@/features/docs/components/filetyping-steps";
import { SectionLabel } from "@/features/start/components/start-page";
import { Info } from "lucide-react";

/** An info button that tells how files are identified, and lists every type that can be. */
export function FiletypingInfo() {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="How files are identified"
          title="How files are identified"
          className="text-muted-foreground"
        >
          <Info className="size-4" />
        </Button>
      </DialogTrigger>
      <DialogContent className="flex h-[88vh] flex-col gap-0 p-0 sm:max-w-5xl">
        <DialogHeader className="gap-1 border-b border-border px-7 py-5">
          <DialogTitle className="text-lg tracking-tight normal-case">How files are identified</DialogTitle>
          <DialogDescription>
            A file&apos;s name can be wrong or missing, so Cipher checks what each file really is, in this order.
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-7 pb-7">
          <div className="pt-6">
            <FiletypingSteps />
          </div>
          <section aria-label="File types" className="mt-7 border-t border-border pt-6">
            <SectionLabel>Every type it can identify</SectionLabel>
            <FiletypeRegistry surface="bg-popover" />
          </section>
        </div>
      </DialogContent>
    </Dialog>
  );
}
