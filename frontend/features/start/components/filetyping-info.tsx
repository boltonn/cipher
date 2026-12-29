"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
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
      <DialogContent className="max-h-[88vh] gap-0 overflow-y-auto p-7 sm:max-w-5xl">
        <DialogTitle className="text-lg tracking-tight normal-case">How files are identified</DialogTitle>
        <DialogDescription className="mt-1 mb-6 text-sm">
          A file&apos;s name can be wrong or missing, so Cipher checks what each file really is, in this order.
        </DialogDescription>
        <FiletypingSteps />
        <section aria-label="File types" className="mt-7 border-t border-border pt-6">
          <SectionLabel>Every type it can identify</SectionLabel>
          <div className="mt-3">
            <FiletypeRegistry />
          </div>
        </section>
      </DialogContent>
    </Dialog>
  );
}
