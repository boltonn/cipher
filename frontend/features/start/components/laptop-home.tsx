"use client";

import { PageLoading } from "@/components/page-loading";
import { ChooseFolder } from "@/features/start/components/choose-folder";
import { StageFiles } from "@/features/start/components/stage-files";
import { SystemCheck } from "@/features/start/components/system-check";
import { useDriveFolder, useStartStatus } from "@/features/start/hooks/use-start";
import { useStartView } from "@/features/start/store";
import type { DriveFolder } from "@/features/start/types";
import { folderToProcess, openTrailOf } from "@/features/start/utils";
import { Home } from "lucide-react";
import { useState } from "react";

/** Home on a laptop: the steps up to staging. A computer that is timed, or skipped that, starts at the files. */
export function LaptopHome() {
  const { data: status } = useStartStatus();
  const { data: drives } = useDriveFolder(undefined);
  const { step, openStep, skippedOn, trail, chosen, openTrail } = useStartView();
  /** What was just started on, shown until its dataset's page has opened. */
  const [begun, setBegun] = useState<DriveFolder>();
  if (!status) return <PageLoading icon={Home} label="Loading…" className="h-full" />;

  const folder = begun ?? folderToProcess(openTrailOf(trail, drives?.folders ?? []), chosen);
  if (folder && (begun || step === "staging")) {
    return (
      <StageFiles
        key={folder.path}
        folder={folder}
        onBegun={() => {
          setBegun(folder);
          openStep(null);
          openTrail([]);
        }}
      />
    );
  }
  const needsCheck = !status.isTimed && skippedOn !== status.computer;
  return (step ?? (needsCheck ? "check" : "files")) === "check" ? <SystemCheck /> : <ChooseFolder />;
}
