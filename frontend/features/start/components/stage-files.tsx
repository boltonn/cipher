"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ProgressBeam } from "@/components/ui/progress-beam";
import { Skeleton } from "@/components/ui/skeleton";
import { useDatasetsList, useEnrichmentProgress } from "@/features/datasets/api";
import { AnalyticPicture } from "@/features/datasets/components/analytic-picture";
import type { Dataset, DatasetStatsResponse, FiletypeBreakdownItem } from "@/features/datasets/types";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { filetypeGroupLabel, filetypeLabel } from "@/features/files/lib/filetype-tree";
import { useRunPlanActions } from "@/features/runs/hooks/use-run-plans";
import { STAGING, type PlanRun, type RunPlan } from "@/features/runs/types";
import { LIVE, stagingProgress, type LargeFiles } from "@/features/runs/utils";
import { FiletypingInfo } from "@/features/start/components/filetyping-info";
import { FiletypeCounts } from "@/features/start/components/file-counts";
import { CARD, SectionLabel, StartPage } from "@/features/start/components/start-page";
import { useDriveSummary, useStartActions, useStartStatus } from "@/features/start/hooks/use-start";
import { useStartView } from "@/features/start/store";
import type { DriveFolder } from "@/features/start/types";
import {
  analyticsHref,
  datasetState,
  errorLine,
  fileCount,
  filesLeft,
  freeName,
  latestSteps,
  STAGING_STEPS,
  stagingTimeLeft,
  stagingTimes,
  stepProgress,
  timeText,
  typesText,
} from "@/features/start/utils";
import { cn, formatBytes } from "@/lib/utils";
import { formatDuration } from "@/features/datasets/request-types";
import {
  ArrowRight,
  Check,
  Folder,
  HardDrive,
  Loader2,
  Pause,
  Play,
  RotateCw,
  Timer,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

/** What staging does, in this order. */
const FEW_SECONDS = 5;
const roughly = (seconds: number) =>
  seconds < FEW_SECONDS ? "a few seconds" : `about ${formatDuration(seconds).replace("~", "")}`;

const PARTS = [
  {
    stepType: STAGING,
    title: "Identify every file",
    about:
      "Works out what each file really is, whatever its name says, and reads it to the end to compute its hash, which finds copies. Large files no analytic reads, such as videos, are hashed after the analytics instead.",
    info: <FiletypingInfo />,
  },
  {
    stepType: "archiveExtraction",
    title: "Open archives",
    about: "Unpacks .zip, .rar and others onto Cipher's own drive, so the files inside are staged too.",
  },
] as const;

/** One of the two: its number, then how far it is, then a tick. */
function StagingPart({
  number,
  title,
  about,
  info,
  step,
  share,
  detail,
}: {
  number: number;
  title: string;
  about: string;
  /** A button that tells more, beside its title. */
  info?: React.ReactNode;
  /** Missing before staging has started. */
  step?: PlanRun;
  share?: number;
  detail?: string;
}) {
  const isLive = !!step && LIVE.includes(step.status);
  const isDone = step?.status === "completed";
  return (
    <li className="flex gap-4">
      <span
        className={cn(
          "flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
          isDone ? "bg-primary text-primary-foreground" : "bg-primary/10 text-primary"
        )}
      >
        {isDone ? (
          <Check className="size-3.5" aria-label="Done" />
        ) : isLive ? (
          <Loader2 className="size-3.5 animate-spin" />
        ) : (
          number
        )}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-6 text-sm leading-7">
          <h2 className="flex items-center gap-1 font-semibold text-foreground">
            {title}
            {info}
          </h2>
          <span className="shrink-0 text-muted-foreground tabular-nums">{detail}</span>
        </div>
        <p className="text-sm leading-relaxed text-muted-foreground">{about}</p>
        {isLive && <ProgressBeam value={share || undefined} label={title} className="mt-4 h-1 rounded-full" />}
      </div>
    </li>
  );
}

/** What staging is, as a picture and its two parts. */
function StagingParts({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-10 p-7">
      <AnalyticPicture
        type={STAGING}
        className="w-80 shrink-0 overflow-hidden rounded-xl border border-border max-lg:hidden"
      />
      <ol className="min-w-0 flex-1 space-y-7">{children}</ol>
    </div>
  );
}

/** What is being staged: its name and size on the left, and something on the right. */
function StagingHead({
  icon: Icon,
  title,
  files,
  children,
}: {
  icon: LucideIcon;
  title: string;
  files: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-8 gap-y-5 px-7 py-6">
      <span className="flex size-11 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
        <Icon className="size-5" />
      </span>
      <div className="-ml-3 min-w-0 flex-1 basis-72">
        <p className="truncate text-base font-semibold text-foreground">{title}</p>
        <div className="mt-1 flex min-w-0 items-center gap-5 text-xs text-muted-foreground tabular-nums">{files}</div>
      </div>
      {children}
    </div>
  );
}

/** The third step: what staging is and how long it takes. It starts with the button, and not before. */
export function StageFiles({ folder, onBegun }: { folder: DriveFolder; onBegun: () => void }) {
  const router = useRouter();
  const { data: summary, isError } = useDriveSummary(folder.path);
  const { data: datasets } = useDatasetsList({ limit: 100, sortBy: "dateLastUpdated", sortOrder: "desc" });
  const { data: status } = useStartStatus();
  const { begin } = useStartActions();
  const openStep = useStartView((state) => state.openStep);
  const [typedName, setTypedName] = useState<string | null>(null);
  const suggested = freeName(folder.name, new Set(datasets?.data.map((dataset) => dataset.name)));
  const name = (typedName ?? suggested).trim();
  const more = summary?.isComplete === false ? "More than " : "";
  const [ssd, disk] = summary
    ? stagingTimes(
        summary,
        status?.check.steps.find((step) => step.stepType === STAGING)
      )
    : [];

  return (
    <StartPage
      step="staging"
      outcomes={{ files: folder.name }}
      title="Stage the files"
      description="Staging goes through every file once, so that you can see what is there before choosing any analytics. Cipher only reads from your drive and never changes anything on it. Nothing has started yet."
      footer={
        <>
          <Button variant="outline" className="mr-auto h-10 px-5" onClick={() => openStep("files")}>
            Back
          </Button>
          {status?.isChecking && (
            <p className="text-xs text-muted-foreground">Can start when the system check is done, or stopped.</p>
          )}
          <Button
            type="submit"
            form="stage-files"
            className="h-10 px-5"
            disabled={!name || status?.isChecking || begin.isPending || begin.isSuccess}
          >
            {begin.isPending || begin.isSuccess ? (
              <Loader2 className="animate-spin" />
            ) : (
              <Play className="fill-current" />
            )}
            Stage files
          </Button>
        </>
      }
    >
      <form
        id="stage-files"
        className={cn(CARD, "divide-y divide-border/60 overflow-hidden")}
        onSubmit={(event) => {
          event.preventDefault();
          begin.mutate(
            { name, path: folder.path },
            {
              onSuccess: ({ id }) => {
                router.push(analyticsHref(id));
                onBegun();
              },
            }
          );
        }}
      >
        <StagingHead
          icon={folder.totalBytes === null ? Folder : HardDrive}
          title={folder.name}
          files={
            isError ? (
              "Couldn't count the files in it."
            ) : !summary ? (
              <Skeleton className="h-4 w-64" aria-label="Counting files" />
            ) : (
              <>
                <span className="shrink-0">
                  {more}
                  {fileCount(summary.fileCount)} · {formatBytes(summary.sizeBytes)}
                </span>
                <FiletypeCounts items={summary.byFiletypeGroup} />
              </>
            )
          }
        >
          <div className="w-72">
            <Label htmlFor="dataset-name" className="mb-1.5 text-xs font-normal text-muted-foreground">
              Name in Cipher
            </Label>
            <Input
              id="dataset-name"
              value={typedName ?? suggested}
              onChange={(event) => setTypedName(event.target.value)}
              maxLength={255}
              className="h-9"
            />
          </div>
        </StagingHead>
        <StagingParts>
          {PARTS.map(({ stepType, ...part }, index) => (
            <StagingPart key={stepType} number={index + 1} {...part} />
          ))}
        </StagingParts>
        {summary && (
          <p className="flex items-center gap-3 px-7 py-5 text-sm text-muted-foreground">
            <Timer className="size-4 shrink-0 text-primary" />
            <span>
              Takes <span className="font-semibold text-foreground tabular-nums">{roughly(ssd.seconds)}</span>
              {disk.seconds >= FEW_SECONDS && (
                <>
                  {" "}
                  from an SSD, or{" "}
                  <span className="font-semibold text-foreground tabular-nums">{roughly(disk.seconds)}</span> from a USB
                  hard disk{more && ", and longer if there is more"}: reading everything depends on the drive
                </>
              )}
              .
              {summary.readLastCount > 0 && (
                <>
                  {" "}
                  {fileCount(summary.readLastCount)} that no analytic reads, such as videos (
                  {formatBytes(summary.readLastBytes)}), {summary.readLastCount === 1 ? "is" : "are"} hashed after your
                  analytics, so {summary.readLastCount === 1 ? "it doesn't" : "they don't"} hold them up.
                </>
              )}
            </span>
          </p>
        )}
      </form>
    </StartPage>
  );
}

/** Files counted by `keyOf`, most first. */
function countBy(items: FiletypeBreakdownItem[], keyOf: (item: FiletypeBreakdownItem) => string) {
  const counts = new Map<string, FiletypeBreakdownItem>();
  for (const item of items) {
    const key = keyOf(item);
    counts.set(key, { ...item, filetype: key, count: item.count + (counts.get(key)?.count ?? 0) });
  }
  return [...counts.values()].sort((a, b) => b.count - a.count);
}

const groupsOf = (large: LargeFiles) => countBy(large.byFiletype, (item) => item.filetypeGroup ?? item.filetype);

/** How many files there are of each kind, as bars, with the types that make up most of each. */
function FoundFiles({ stats, left }: { stats: DatasetStatsResponse; left: LargeFiles | null }) {
  const groups = countBy([...stats.byFiletypeGroup, ...(left ? groupsOf(left) : [])], (item) => item.filetype);
  const types = countBy([...stats.byFiletype, ...(left?.byFiletype ?? [])], (item) => item.filetype);
  const most = Math.max(...groups.map((item) => item.count));
  const typesOf = (group: string) =>
    types
      .filter((item) => item.filetypeGroup === group)
      .slice(0, 4)
      .map((item: FiletypeBreakdownItem) => filetypeLabel(item.filetype))
      .join(", ");
  return (
    <section aria-label="What it found" className="px-7 py-6">
      <div className="mb-3 flex items-center gap-1">
        <SectionLabel>What it found</SectionLabel>
        <FiletypingInfo />
      </div>
      <ul className="space-y-1">
        {groups.map(({ filetype: group, count }) => (
          <li key={group} className="grid h-9 grid-cols-[11rem_minmax(0,1fr)_5rem_12rem] items-center gap-5 text-sm">
            <span className="flex items-center gap-3 font-medium text-foreground">
              <FiletypeGroupIcon filetypeGroup={group} className="size-4 text-primary" />
              {filetypeGroupLabel(group)}
            </span>
            <span
              aria-hidden
              className="h-1.5 min-w-1.5 rounded-full bg-primary"
              style={{ width: `${(count / most) * 100}%` }}
            />
            <span className="text-right text-foreground tabular-nums">{count.toLocaleString()}</span>
            <span className="truncate text-xs text-muted-foreground">{typesOf(group)}</span>
          </li>
        ))}
      </ul>
      {left && (
        <p className="mt-4 text-sm text-muted-foreground">
          {fileCount(left.count)} that no analytic reads ({typesText(left.byFiletype)}, {formatBytes(left.bytes)}){" "}
          {left.count === 1 ? "is" : "are"} hashed after your analytics. Until then {left.count === 1 ? "it" : "they"}{" "}
          can&apos;t be opened here.
        </p>
      )}
    </section>
  );
}

/** The third step once it has started: how far it is, what stopped it, and at the end what it found. */
export function StagingProgress({
  dataset,
  stats,
  plan,
}: {
  dataset: Dataset;
  stats: DatasetStatsResponse;
  plan: RunPlan | undefined;
}) {
  const router = useRouter();
  const { openTrail, openStep, setAddingTo } = useStartView();
  const { cancelPlan, requeuePlan } = useRunPlanActions();
  const steps = latestSteps(plan ? [plan] : []).filter((step) => STAGING_STEPS.has(step.stepType));
  const { status, isRunning, failed } = datasetState(plan ? [{ ...plan, steps }] : []);
  const { data: progress } = useEnrichmentProgress(dataset.id, { isLive: isRunning });
  const identifying = steps.find((step) => step.stepType === STAGING);
  const secondsLeft = identifying && LIVE.includes(identifying.status) ? stagingTimeLeft(identifying) : undefined;
  const found = identifying && stagingProgress(identifying);
  const unreadable = found?.unreadable ?? 0;
  const left = plan ? filesLeft([plan]) : null;
  const chooseOthers = () => {
    openTrail([]);
    openStep("files");
    router.push("/");
  };
  const isEmpty = status === "notStarted" && !found?.staged && !found?.alreadyStaged && !stats.totalFiles;
  const isStaged = status === "notStarted" && stats.totalFiles > 0;
  const archives = progress?.find((entry) => entry.enrichmentType === "archiveExtraction")?.total ?? 0;
  const isBusy = cancelPlan.isPending || requeuePlan.isPending || status === "pausing";

  const text: { title: string; description: string } = failed.length
    ? {
        title: "Couldn't stage every file",
        description: "Check that the drive is still connected, then try again. What was staged up to now is kept.",
      }
    : isEmpty
      ? unreadable
        ? {
            title: "None of these files could be read",
            description: "The drive may be damaged, or its files locked. Try another folder or drive.",
          }
        : { title: "There are no files here", description: "Choose another folder or drive." }
      : status === "waiting"
        ? { title: "Waiting to stage the files", description: "It starts by itself once this computer is free." }
        : isRunning
          ? {
              title: "Staging the files",
              description: "Keep the drive connected. You can open other pages: this goes on by itself.",
            }
          : status === "paused"
            ? { title: "Staging is paused", description: "It goes on where it stopped. The files up to now are kept." }
            : {
                title: "The files are staged",
                description: "This is what is there. Next, choose what to find out about these files.",
              };

  const detailOf = (step: PlanRun, detail: string | undefined, share = 0) => {
    if (step.status === "queued") return status === "waiting" ? undefined : "Next";
    if (step.status === "completed") {
      if (step.stepType === STAGING) return fileCount(step.unitCount);
      return archives ? `${archives.toLocaleString()} opened` : "There were none";
    }
    if (!LIVE.includes(step.status)) return undefined;
    if (step.stepType === STAGING || !share) return detail ?? "Starting…";
    return `${Math.round(share * archives).toLocaleString()} of ${archives.toLocaleString()} archives`;
  };

  return (
    <StartPage
      step="staging"
      outcomes={{ files: dataset.name }}
      title={text.title}
      description={text.description}
      footer={
        isEmpty ? (
          <Button className="h-10 px-5" onClick={chooseOthers}>
            Choose other files
          </Button>
        ) : (
          <>
            {!isStaged && (
              <Button
                variant="outline"
                className="mr-auto h-10 px-5"
                disabled={cancelPlan.isPending}
                onClick={() =>
                  plan && isRunning ? cancelPlan.mutate(plan.planId, { onSuccess: chooseOthers }) : chooseOthers()
                }
              >
                {isRunning ? "Stop and choose other files" : "Choose other files"}
              </Button>
            )}
            {plan && (isRunning || status === "pausing") && (
              <Button
                variant="outline"
                className="h-10 px-5"
                disabled={isBusy}
                onClick={() => cancelPlan.mutate(plan.planId)}
              >
                {isBusy ? <Loader2 className="animate-spin" /> : <Pause className="fill-current" />}
                {isBusy ? "Pausing…" : "Pause"}
              </Button>
            )}
            {plan && (failed.length > 0 || status === "paused") ? (
              <Button className="h-10 px-5" disabled={isBusy} onClick={() => requeuePlan.mutate(plan.planId)}>
                {isBusy ? (
                  <Loader2 className="animate-spin" />
                ) : failed.length ? (
                  <RotateCw />
                ) : (
                  <Play className="fill-current" />
                )}
                {failed.length ? "Try again" : "Resume"}
              </Button>
            ) : (
              <Button className="h-10 px-5" disabled={isRunning} onClick={() => setAddingTo(dataset.id)}>
                Choose analytics <ArrowRight />
              </Button>
            )}
          </>
        )
      }
    >
      {!isEmpty && (
        <section aria-label="Staging" className={cn(CARD, "divide-y divide-border/60 overflow-hidden")}>
          <StagingHead
            icon={Folder}
            title={dataset.name}
            files={
              stats.totalFiles > 0 ? (
                <>
                  <span className="shrink-0">
                    {fileCount(stats.totalFiles + (left?.count ?? 0))} ·{" "}
                    {formatBytes(stats.totalSizeBytes + (left?.bytes ?? 0))}
                    {isStaged &&
                      archives > 0 &&
                      ` · ${archives.toLocaleString()} archive${archives === 1 ? "" : "s"} opened`}
                  </span>
                  {isRunning && <FiletypeCounts items={stats.byFiletypeGroup} />}
                </>
              ) : (
                isRunning &&
                status !== "waiting" &&
                (found?.total && found.totalBytes ? (
                  <>
                    <span className="shrink-0">
                      {fileCount(found.total)} · {formatBytes(found.totalBytes)} to read
                    </span>
                    {found.large && <FiletypeCounts items={groupsOf(found.large)} />}
                  </>
                ) : (
                  "Counting the files…"
                ))
              )
            }
          >
            {secondsLeft !== undefined && (
              <p className="text-right text-xl font-semibold tracking-tight text-foreground tabular-nums">
                {timeText(Math.max(secondsLeft, 1))} left
              </p>
            )}
          </StagingHead>
          {!isStaged && (
            <StagingParts>
              {PARTS.map(({ stepType, ...part }, index) => {
                const step = steps.find((it) => it.stepType === stepType);
                const { share, detail } = step
                  ? stepProgress(
                      step,
                      progress?.find((entry) => entry.enrichmentType === stepType)
                    )
                  : {};
                return (
                  <StagingPart
                    key={stepType}
                    number={index + 1}
                    {...part}
                    step={step}
                    share={share}
                    detail={step && detailOf(step, detail, share)}
                  />
                );
              })}
            </StagingParts>
          )}
          {failed.map((step) => (
            <p
              key={step.id}
              className="flex gap-3 bg-destructive/[0.06] px-7 py-4 text-sm leading-relaxed text-foreground"
            >
              <TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" />
              {step.errorMessage ? errorLine(step.errorMessage) : "It stopped without saying why."}
            </p>
          ))}
          {unreadable > 0 && (
            <div className="flex gap-3 bg-warning/[0.06] px-7 py-4 text-sm leading-relaxed">
              <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" />
              <div className="min-w-0">
                <p className="text-foreground">
                  {unreadable === 1 ? "1 file or folder" : `${unreadable.toLocaleString()} files or folders`}{" "}
                  couldn&apos;t be read and {unreadable === 1 ? "is" : "are"} left out: locked, or on a damaged part of
                  the drive.
                </p>
                <p className="mt-0.5 truncate text-muted-foreground" title={found?.unreadablePaths.join("\n")}>
                  {found?.unreadablePaths.slice(0, 3).join(", ")}
                  {unreadable > 3 && ` and ${(unreadable - 3).toLocaleString()} more`}
                </p>
              </div>
            </div>
          )}
          {isStaged && <FoundFiles stats={stats} left={left} />}
        </section>
      )}
    </StartPage>
  );
}
