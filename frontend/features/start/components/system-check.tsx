"use client";

import { Button } from "@/components/ui/button";
import { ProgressBeam } from "@/components/ui/progress-beam";
import { AnalyticPicture } from "@/features/datasets/components/analytic-picture";
import { FINISHED, LIVE } from "@/features/runs/utils";
import { StepIcon, stepDescription } from "@/features/start/components/analytic-row";
import { CARD, StartPage } from "@/features/start/components/start-page";
import { useStartActions, useStartStatus } from "@/features/start/hooks/use-start";
import { useStartView } from "@/features/start/store";
import type { CheckedStep } from "@/features/start/types";
import { describeComputer, speedOf, stepLabel } from "@/features/start/utils";
import { cn } from "@/lib/utils";
import { format, parseISO } from "date-fns";
import { ArrowRight, Cpu, Gpu, Loader2, MemoryStick, Play, RotateCw, TriangleAlert } from "lucide-react";

/** The one being timed: what it does as a picture and in words, and how many are done. */
function TimingNow({ steps }: { steps: CheckedStep[] }) {
  const finished = steps.filter((step) => FINISHED.includes(step.status)).length;
  const current = steps.find((step) => LIVE.includes(step.status)) ?? steps[finished];
  return (
    <div className="flex items-center gap-7 border-b border-border/60 p-6">
      <AnalyticPicture
        key={current?.stepType}
        type={current?.stepType ?? ""}
        className="w-64 shrink-0 animate-in overflow-hidden rounded-xl border border-border duration-500 fade-in-0 max-md:hidden"
      />
      <div className="min-w-0 flex-1">
        <p className="text-xs text-muted-foreground">Timing now</p>
        <p className="mt-1 truncate text-xl font-semibold tracking-tight text-foreground">
          {current ? stepLabel(current.stepType) : "Starting…"}
        </p>
        <p className="mt-1 text-sm text-muted-foreground">{current && stepDescription(current.stepType)}</p>
        <ProgressBeam
          label="System check"
          value={steps.length ? finished / steps.length : undefined}
          className="mt-6 h-1 rounded-full"
        />
        <p className="mt-2.5 text-xs text-muted-foreground tabular-nums">
          {finished} of {steps.length} timed
        </p>
      </div>
    </div>
  );
}

/** A step of the check: waiting, being timed, or how fast it is here. */
function TimedStep({ step }: { step: CheckedStep }) {
  const isLive = LIVE.includes(step.status);
  const speed = speedOf(step);
  return (
    <li className={cn("flex h-10 items-center gap-3 rounded-lg px-3 text-sm", isLive && "bg-primary/10")}>
      {isLive ? (
        <Loader2 className="size-4 shrink-0 animate-spin text-primary" />
      ) : (
        <StepIcon stepType={step.stepType} className={speed ? "text-primary" : "text-muted-foreground/60"} />
      )}
      <span
        className={cn("min-w-0 flex-1 truncate", speed || isLive ? "text-foreground" : "text-muted-foreground")}
        title={step.errorMessage ?? undefined}
      >
        {stepLabel(step.stepType)}
      </span>
      <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
        {step.status === "failed" ? "Couldn't be timed" : speed}
      </span>
    </li>
  );
}

/** The first step, once per computer and optional: times the analytics on the sample files, for the estimates. */
export function SystemCheck() {
  const { data: status } = useStartStatus();
  const { checkComputer, stopCheck } = useStartActions();
  const { openStep, skipCheck } = useStartView();
  if (!status) return null;

  const { isChecking, isTimed, computer, check } = status;
  const { gpu, processor, memory } = describeComputer(computer);
  const failed = isChecking ? [] : check.steps.filter((step) => step.status === "failed");
  const run = (
    <Button
      variant={isTimed ? "outline" : "default"}
      className="h-10 px-5"
      onClick={() => checkComputer.mutate()}
      disabled={checkComputer.isPending || !status.hasGpu || status.isOnBattery}
    >
      {checkComputer.isPending ? (
        <Loader2 className="animate-spin" />
      ) : isTimed ? (
        <RotateCw />
      ) : (
        <Play className="fill-current" />
      )}
      {isTimed ? "Run again" : "Run system check"}
    </Button>
  );
  const goOn = (
    <Button className="h-10 px-5" onClick={() => openStep("files")}>
      {isChecking ? "Choose files meanwhile" : "Continue"} <ArrowRight />
    </Button>
  );

  return (
    <StartPage
      step="check"
      title={isChecking ? "Running the system check" : isTimed ? "System check complete" : "System check"}
      description={
        isChecking ? (
          <>
            More than 200 sample files go through these analytics, once, to measure how fast each one is on this
            computer. None of your own files are read.{" "}
            <span className="text-foreground">It usually takes about 10 minutes.</span>
          </>
        ) : isTimed ? (
          <>
            Time estimates now use the speeds below, measured on this computer
            {check.dateCreated && ` on ${format(parseISO(check.dateCreated), "MMMM d")}`}. It doesn&apos;t need to run
            again here.
          </>
        ) : (
          <>
            A one-time run of more than 200 sample files through the analytics below, to measure how fast each one is on
            this computer. The time estimates you see later are based on it.{" "}
            <span className="text-foreground">It usually takes about 10 minutes.</span>
          </>
        )
      }
      footer={
        isChecking ? (
          <>
            <Button
              variant="outline"
              className="h-10 px-5"
              onClick={() => stopCheck.mutate()}
              disabled={stopCheck.isPending}
            >
              {stopCheck.isPending ? "Stopping…" : "Stop"}
            </Button>
            {goOn}
          </>
        ) : isTimed ? (
          <>
            {run}
            {goOn}
          </>
        ) : (
          <>
            <p className="mr-auto text-xs text-muted-foreground">
              Without it, times are missing or based on another computer. You can run it later.
            </p>
            <Button variant="outline" className="h-10 px-5" onClick={() => skipCheck(computer)}>
              Skip for now
            </Button>
            {run}
          </>
        )
      }
    >
      <section aria-label="This computer" className={cn(CARD, "overflow-hidden")}>
        <dl className="grid divide-border/60 border-b border-border/60 max-sm:divide-y sm:grid-cols-3 sm:divide-x">
          {[
            { label: "Graphics", value: gpu ?? "No NVIDIA card found", Icon: Gpu },
            { label: "Processor", value: processor, Icon: Cpu },
            { label: "Memory", value: memory, Icon: MemoryStick },
          ].map(({ label, value, Icon }) => (
            <div key={label} className="flex min-w-0 items-center gap-4 px-6 py-5">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
                <Icon className="size-4.5" />
              </span>
              <div className="min-w-0">
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="mt-0.5 truncate text-sm font-semibold text-foreground" title={value}>
                  {value}
                </dd>
              </div>
            </div>
          ))}
        </dl>
        {isChecking && <TimingNow steps={check.steps} />}
        <ol className="grid gap-x-4 p-3 @2xl:grid-cols-2 @4xl:grid-cols-3">
          {check.steps.map((step) => (
            <TimedStep key={step.stepType} step={step} />
          ))}
        </ol>
        {failed.length > 0 && (
          <p className="flex gap-2.5 border-t border-border/60 px-6 py-4 text-xs leading-relaxed text-warning">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
            {failed.map((step) => stepLabel(step.stepType)).join(", ")} couldn&apos;t be timed, so its times come from
            another computer or aren&apos;t shown.
          </p>
        )}
      </section>
    </StartPage>
  );
}
