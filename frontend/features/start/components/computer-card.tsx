"use client";

import { Button } from "@/components/ui/button";
import { RUN_STATUS_ICON } from "@/features/runs/components/run-status-icon";
import { FINISHED } from "@/features/runs/utils";
import { useStartActions } from "@/features/start/hooks/use-start";
import type { StartStatus } from "@/features/start/types";
import { stepLabel } from "@/features/start/utils";
import { AlertTriangle, BatteryLow, Check, Laptop, Loader2 } from "lucide-react";

/** The hardware, and the system check that tests and times every analytic on it. */
export function ComputerCard({ status }: { status: StartStatus }) {
  const { checkComputer, stopCheck } = useStartActions();
  const steps = status.check?.steps ?? [];
  const finished = steps.filter((step) => FINISHED.includes(step.status)).length;
  const failed = status.isChecking ? [] : steps.filter((step) => step.status === "failed");

  return (
    <section className="rounded-2xl border border-border bg-muted/40 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <Laptop className="size-5 shrink-0 text-primary" />
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-foreground">{status.computer}</p>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
              {status.isChecking ? (
                `System check running${steps.length ? ` · ${finished} of ${steps.length} analytics tested` : "…"}`
              ) : status.isTimed ? (
                <>
                  <Check className="size-3 text-primary" /> System check complete. Time estimates are measured on this
                  hardware.
                </>
              ) : (
                "Optional, once per computer: tests each analytic on sample files so time estimates match this hardware. About 10 minutes."
              )}
            </p>
          </div>
        </div>
        {status.isChecking ? (
          <Button variant="outline" size="sm" onClick={() => stopCheck.mutate()} disabled={stopCheck.isPending}>
            {stopCheck.isPending && <Loader2 className="animate-spin" />}
            Stop
          </Button>
        ) : (
          <Button
            variant={status.isTimed ? "ghost" : "default"}
            size="sm"
            onClick={() => checkComputer.mutate()}
            disabled={checkComputer.isPending || !status.hasGpu || status.isOnBattery}
          >
            {checkComputer.isPending && <Loader2 className="animate-spin" />}
            {status.isTimed ? "Run again" : "Run system check"}
          </Button>
        )}
      </div>

      {status.isOnBattery && (
        <p className="mt-3 flex items-center gap-2 text-xs text-destructive">
          <BatteryLow className="size-3.5 shrink-0" />
          Running on battery, which is many times slower. Plug in the charger.
        </p>
      )}

      {!status.hasGpu && (
        <p className="mt-3 flex items-center gap-2 text-xs text-destructive">
          <AlertTriangle className="size-3.5 shrink-0" />
          No NVIDIA graphics card was found. Most analytics need one.
        </p>
      )}

      {status.isChecking && steps.length > 0 && (
        <ul className="mt-4 grid gap-x-6 gap-y-1.5 border-t border-border/60 pt-4 sm:grid-cols-2 lg:grid-cols-3">
          {steps.map((step) => (
            <li key={step.stepType} className="flex items-center gap-2 text-xs text-foreground">
              {RUN_STATUS_ICON[step.status]}
              {stepLabel(step.stepType)}
            </li>
          ))}
        </ul>
      )}

      {failed.length > 0 && (
        <div className="mt-3 text-xs">
          <p className="flex items-center gap-2 text-destructive">
            <AlertTriangle className="size-3.5 shrink-0" />
            Failed in the last system check: {failed.map((step) => stepLabel(step.stepType)).join(", ")}
          </p>
        </div>
      )}
    </section>
  );
}
