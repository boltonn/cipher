"use client";

import { Button } from "@/components/ui/button";
import { useStartView } from "@/features/start/store";
import { Plus } from "lucide-react";
import Link from "next/link";

/** Starts on another folder. */
export function ProcessFolderButton() {
  const { openTrail, openStep } = useStartView();
  return (
    <Button asChild size="sm" className="h-9 text-xs font-medium">
      <Link
        href="/"
        onClick={() => {
          openTrail([]);
          openStep("files");
        }}
      >
        <Plus /> Process files
      </Link>
    </Button>
  );
}
