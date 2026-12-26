"use client";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { ComputerCard } from "@/features/start/components/computer-card";
import { FolderPicker } from "@/features/start/components/folder-picker";
import { StartSteps } from "@/features/start/components/start-steps";
import { useIsMenuHidden, useStartStatus } from "@/features/start/hooks/use-start";
import { useMe } from "@/features/users/hooks/use-me";
import { PAGE_CONTAINER, PAGE_READING } from "@/lib/layout";
import { cn } from "@/lib/utils";
import { FolderInput } from "lucide-react";

/** Check the computer, then pick the folder to work on. */
export default function StartPage() {
  const { data: me } = useMe();
  const { data: status, isError, refetch } = useStartStatus();
  const isMenuHidden = useIsMenuHidden();
  const isRefused = me?.isAdmin === false || status?.isAvailable === false;

  return (
    <div className={cn(PAGE_CONTAINER, "pb-20 pt-6")}>
      <PageHeader eyebrow="Process files" />
      <div className={cn(PAGE_READING, "space-y-6", isMenuHidden && "mx-auto")}>
        {isRefused ? (
          <EmptyState
            icon={FolderInput}
            title="Not available here"
            body="This is for a computer with data drives plugged into it, and needs an admin."
          />
        ) : isError ? (
          <PageError onRetry={() => refetch()} />
        ) : !status ? (
          <PageLoading icon={FolderInput} label="Looking at this computer…" />
        ) : (
          <>
            <StartSteps step={1} />
            <ComputerCard status={status} />
            <FolderPicker isDisabled={status.isChecking} />
          </>
        )}
      </div>
    </div>
  );
}
