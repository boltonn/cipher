"use client";

import { PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import type { DatasetRequest } from "@/features/datasets/types";
import { ConnectDrive } from "@/features/start/components/connect-drive";
import { LiveDatasetCard } from "@/features/start/components/dataset-status-card";
import { DrivePicker, FolderPicker } from "@/features/start/components/folder-picker";
import { SectionLabel, StartPage } from "@/features/start/components/start-page";
import { useDatasetsWithRuns, useDriveFolder, useDriveSummary } from "@/features/start/hooks/use-start";
import { useStartView } from "@/features/start/store";
import { datasetState, folderToProcess, openTrailOf } from "@/features/start/utils";
import { ArrowRight, FolderInput } from "lucide-react";
import Link from "next/link";

const RECENT: DatasetRequest = { kind: "files", sortBy: "dateLastUpdated", sortOrder: "desc", limit: 9, page: 1 };

/** The second step: everything on a drive, or one folder of it. Datasets processed before are a click away. */
export function ChooseFolder() {
  const { data: drives } = useDriveFolder(undefined);
  const { datasets, total, plans } = useDatasetsWithRuns(RECENT);
  const { trail, openTrail, chosen, chooseFolder, openStep } = useStartView();
  const connected = drives?.folders ?? [];
  const open = openTrailOf(trail, connected);
  const folder = folderToProcess(open, chosen);
  const { data: summary } = useDriveSummary(folder?.path);
  const live = datasets
    .map((dataset) => ({ dataset, plans: plans?.get(dataset.id) ?? [] }))
    .filter((row) => datasetState(row.plans).isLive);
  const isConnected = !drives || connected.length > 0;

  return (
    <StartPage
      step="files"
      title={isConnected ? "Choose the files to process" : "Connect the drive with your files"}
      description={
        isConnected
          ? "Everything on the drive, or only one folder of it. Cipher reads your files and never changes anything on the drive."
          : "Cipher reads your files from another drive and never changes anything on it."
      }
      actions={
        total > 0 && (
          <Button asChild variant="outline" className="h-10 px-4">
            <Link href="/datasets">
              Go to your {total === 1 ? "dataset" : `${total.toLocaleString()} datasets`} <ArrowRight />
            </Link>
          </Button>
        )
      }
      footer={
        <Button
          className="h-10 px-5"
          onClick={() => openStep("staging")}
          disabled={!folder || (summary?.isComplete && !summary.fileCount)}
        >
          Continue <ArrowRight />
        </Button>
      }
    >
      <div className="space-y-6">
        {live.length > 0 && (
          <section aria-label="In progress">
            <SectionLabel className="mb-3">In progress</SectionLabel>
            <ul className="space-y-4">
              {live.map((row) => (
                <LiveDatasetCard key={row.dataset.id} {...row} />
              ))}
            </ul>
          </section>
        )}
        {!drives ? (
          <PageLoading icon={FolderInput} label="Looking for drives…" className="py-24" />
        ) : !connected.length ? (
          <ConnectDrive />
        ) : (
          <>
            <section aria-label="Drive">
              <SectionLabel className="mb-3">{folder ? "Drive" : "Choose a drive"}</SectionLabel>
              <DrivePicker drives={connected} openPath={open[0]?.path} onOpen={(drive) => openTrail([drive])} />
            </section>
            {folder && (
              <section aria-label="Files">
                <SectionLabel className="mb-3">What to process</SectionLabel>
                <FolderPicker
                  key={open.at(-1)?.path}
                  trail={open}
                  chosen={folder}
                  onChoose={chooseFolder}
                  onOpen={openTrail}
                />
              </section>
            )}
          </>
        )}
      </div>
    </StartPage>
  );
}
