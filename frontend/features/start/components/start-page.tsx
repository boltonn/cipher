"use client";

import { EmptyState } from "@/components/empty-state";
import { PageError, PageLoading } from "@/components/page-loading";
import {
  Stepper,
  StepperDescription,
  StepperIndicator,
  StepperItem,
  StepperNav,
  StepperSeparator,
  StepperTitle,
  StepperTrigger,
} from "@/components/ui/stepper";
import { FINISHED } from "@/features/runs/utils";
import { useStartStatus } from "@/features/start/hooks/use-start";
import { useStartView } from "@/features/start/store";
import { START_STEPS, type StartStep } from "@/features/start/types";
import { useMe } from "@/features/users/hooks/use-me";
import { PAGE_CONTAINER } from "@/lib/layout";
import { cn } from "@/lib/utils";
import { BatteryLow, FolderInput, TriangleAlert } from "lucide-react";
import { useRouter } from "next/navigation";

/** The look of every card in the app's own dataset pages. */
export const CARD = "rounded-2xl border border-border bg-muted/40 backdrop-blur-2xl";

/** What would make everything here slow or impossible, above whatever the page shows. */
function ComputerWarning({ icon: Icon, children }: { icon: typeof BatteryLow; children: React.ReactNode }) {
  return (
    <p className="mb-6 flex items-center gap-2.5 rounded-xl border border-warning/30 bg-warning/10 px-4 py-2.5 text-xs text-warning">
      <Icon className="size-4 shrink-0" /> {children}
    </p>
  );
}

/** What came out of the steps before this one: the chosen drive, how many files there are. */
type StepOutcomes = Partial<Record<StartStep, string>>;

const TITLES: Record<StartStep, string> = {
  check: "System check",
  files: "Files",
  staging: "Staging",
  analytics: "Analytics",
};

/** Where this page is on the way from a new computer to results. Earlier steps can be opened until the files are staged. */
function StartSteps({ current, outcomes = {} }: { current: StartStep; outcomes?: StepOutcomes }) {
  const { data: status } = useStartStatus();
  const { skippedOn, openStep } = useStartView();
  const router = useRouter();
  const position = START_STEPS.indexOf(current);
  const checked = status?.check.steps ?? [];
  const about: Record<StartStep, string> = {
    check: status?.isChecking
      ? `${checked.filter((step) => FINISHED.includes(step.status)).length} of ${checked.length} timed`
      : status?.isTimed
        ? "Done"
        : skippedOn === status?.computer
          ? "Skipped"
          : "Optional",
    files: "Choose what to process",
    staging: "See what is there",
    analytics: "Choose what to run",
    ...outcomes,
  };

  return (
    <nav aria-label="Steps" className="mb-10">
      <Stepper
        value={position + 1}
        onValueChange={(value) => {
          openStep(START_STEPS[value - 1]);
          router.push("/");
        }}
      >
        <StepperNav>
          {START_STEPS.map((step, index) => {
            const isCheck = step === "check";
            const Item = current !== "analytics" && index < position ? StepperTrigger : "div";
            return (
              <StepperItem
                key={step}
                step={index + 1}
                completed={step !== current && (isCheck ? !!status?.isTimed : index < position)}
                loading={isCheck && step !== current && status?.isChecking}
                aria-current={step === current ? "step" : undefined}
              >
                <Item className="flex items-center gap-3 rounded-md text-left">
                  <StepperIndicator className="size-8 text-xs" />
                  <span className="grid gap-0.5">
                    <StepperTitle>{TITLES[step]}</StepperTitle>
                    <StepperDescription className="hidden max-w-40 truncate tabular-nums @3xl:block">
                      {about[step]}
                    </StepperDescription>
                  </span>
                </Item>
                {index < START_STEPS.length - 1 && <StepperSeparator className="mx-5" />}
              </StepperItem>
            );
          })}
        </StepperNav>
      </Stepper>
    </nav>
  );
}

/** A page of the guided start: only for an admin, on a computer that data drives are connected to. */
export function StartPage({
  step,
  outcomes,
  title,
  description,
  actions,
  footer,
  children,
}: {
  /** Which of the steps this is; none for a page after them, which is as wide as the rest of the app. */
  step?: StartStep;
  outcomes?: StepOutcomes;
  title?: React.ReactNode;
  description?: React.ReactNode;
  /** Beside the title. */
  actions?: React.ReactNode;
  /** The way on, always in view below what scrolls. */
  footer?: React.ReactNode;
  children?: React.ReactNode;
}) {
  const { data: me } = useMe();
  const { data: status, isError, refetch } = useStartStatus();
  const container = cn(PAGE_CONTAINER, "@container", step && "max-w-6xl");

  if (me?.isAdmin === false || status?.isAvailable === false) {
    return (
      <EmptyState
        icon={FolderInput}
        title="Not available here"
        body="This is for a computer with data drives connected to it, and needs an admin."
        className="m-6"
      />
    );
  }
  if (isError) return <PageError onRetry={() => refetch()} className="m-6" />;
  if (!status) return <PageLoading icon={FolderInput} label="Loading…" className="h-full" />;

  return (
    <div className="flex h-full flex-col">
      <div data-page-scroll className="min-h-0 flex-1 overflow-y-auto">
        <div className={cn(container, step ? "py-8" : "pt-5 pb-10")}>
          {step && <StartSteps current={step} outcomes={outcomes} />}
          {!status.hasGpu && (
            <ComputerWarning icon={TriangleAlert}>
              No NVIDIA graphics card found, which most analytics need.
            </ComputerWarning>
          )}
          {status.isOnBattery && (
            <ComputerWarning icon={BatteryLow}>
              On battery, which is many times slower. Plug in the charger.
            </ComputerWarning>
          )}
          {title && (
            <div className="mb-6 flex items-end justify-between gap-8">
              <div className="max-w-3xl">
                <h1 className="text-2xl font-semibold tracking-tight text-foreground">{title}</h1>
                <div className="mt-2 text-sm leading-relaxed text-muted-foreground">{description}</div>
              </div>
              {actions && <div className="shrink-0">{actions}</div>}
            </div>
          )}
          {children}
        </div>
      </div>
      {footer && (
        <div className="shrink-0 border-t border-border bg-card/55 backdrop-blur-xl dark:bg-sidebar/85">
          <div className={cn(container, "flex min-h-18 flex-wrap items-center justify-end gap-3 py-4")}>{footer}</div>
        </div>
      )}
    </div>
  );
}

export function SectionLabel({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <h2 className={cn("text-[11px] font-semibold tracking-wide text-muted-foreground uppercase", className)}>
      {children}
    </h2>
  );
}
