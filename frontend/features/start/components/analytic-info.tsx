"use client";

import { PageError } from "@/components/page-loading";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useEnrichmentConfig } from "@/features/datasets/api";
import { AnalyticPicture } from "@/features/datasets/components/analytic-picture";
import { metaFor } from "@/features/datasets/enrichment-steps";
import { allPrerequisites, defaultText, paramsFor } from "@/features/datasets/request-types";
import { SchemaTable } from "@/features/docs/components/schema-table";
import { useOpenApi } from "@/features/docs/hooks/use-openapi";
import { SERVICES } from "@/features/docs/lib/analytics";
import { displayName, schemaFields } from "@/features/docs/lib/openapi";
import { FiletypeGroupIcon } from "@/features/files/components/filetype-group-icon";
import { filetypeGroupLabel, filetypeLabel } from "@/features/files/lib/filetype-tree";
import { stepDescription, StepIcon } from "@/features/start/components/analytic-row";
import { SectionLabel } from "@/features/start/components/start-page";
import { useStartStatus } from "@/features/start/hooks/use-start";
import { speedOf, stepLabel, STAGING_STEPS } from "@/features/start/utils";
import { ArrowRight, ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { Fragment, useRef } from "react";

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-4 py-2.5 text-sm leading-relaxed">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-foreground first-letter:uppercase">{children}</dd>
    </div>
  );
}

/** The fields of what it saves, as the documentation lists them. */
function SavedFields({ schema }: { schema: string }) {
  const { data, isError, refetch } = useOpenApi();
  if (isError) return <PageError title="Couldn't load the schema" onRetry={() => refetch()} />;
  if (!data) return <Skeleton className="h-48 rounded-lg" aria-label="Loading the schema" />;
  return <SchemaTable fields={schemaFields(schema, data.components.schemas)} />;
}

/** Everything about one analytic, in a window: what it does, on which files, with what model, and what it saves. */
export function AnalyticInfo({
  type,
  order,
  dependencies: needsHere,
  facts,
  action,
  onOpen,
  onClose,
}: {
  type: string;
  /** Every analytic in the order of the page, to leaf through. */
  order: string[];
  /** What each needs for the files at hand; what it needs in general when left out. */
  dependencies?: Record<string, string[]>;
  /** What is true of it for this dataset. */
  facts: { label: string; value: React.ReactNode }[];
  /** At the bottom right. */
  action?: React.ReactNode;
  onOpen: (type: string) => void;
  onClose: () => void;
}) {
  const { data: config } = useEnrichmentConfig();
  const { data: status } = useStartStatus();
  const scrollRef = useRef<HTMLDivElement>(null);
  const { note, neededFor, service, schema } = metaFor(type);
  const { role, tech, description, engines } = (service && SERVICES[service]) || {};
  const position = order.indexOf(type);
  const [previous, next] = [order[position - 1], order[position + 1]];

  const dependencies = needsHere ?? config?.dependencies ?? {};
  const places = config?.pipelineOrder ?? [];
  const before = new Set([
    ...allPrerequisites(dependencies, type),
    ...allPrerequisites(config?.dependencies ?? {}, type),
  ]);
  /** Everything that has to run first, in the order it runs. */
  const needs = places.filter((other) => before.has(other) && !STAGING_STEPS.has(other));
  const usedBy = places.filter((other) => dependencies[other]?.includes(type));
  const waitsFor = (config?.runsAfter[type] ?? []).filter((other) => !before.has(other) && !STAGING_STEPS.has(other));
  const reads = config?.defaultFiles[type];
  const settings = paramsFor(type).filter((param) => !param.isTuning && param.kind !== "filetypes");
  const checked = status?.check.steps.find((step) => step.stepType === type);
  const speed = checked && speedOf(checked);

  const open = (other: string) => {
    onOpen(other);
    scrollRef.current?.scrollTo({ top: 0 });
  };
  const links = (types: string[], separator = ", ") =>
    types.map((other, index) => (
      <Fragment key={other}>
        {index > 0 && separator}
        <button type="button" className="font-medium text-primary hover:underline" onClick={() => open(other)}>
          {stepLabel(other)}
        </button>
      </Fragment>
    ));

  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent
        className="flex max-h-[88vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-5xl"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          (event.currentTarget as HTMLElement).focus();
        }}
        onKeyDown={(event) => {
          const to = event.key === "ArrowLeft" ? previous : event.key === "ArrowRight" ? next : undefined;
          if (to) open(to);
        }}
      >
        <div className="flex shrink-0 items-center gap-4 border-b border-border py-5 pr-14 pl-7">
          <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10">
            <StepIcon stepType={type} className="size-5 text-primary" />
          </span>
          <div className="min-w-0">
            <DialogTitle className="flex items-center gap-3 text-lg leading-6 tracking-tight normal-case">
              {stepLabel(type)}
              {role && (
                <Badge
                  variant="outline"
                  className={
                    role === "AI/ML"
                      ? "border-annotation/40 bg-annotation/10 text-annotation"
                      : "border-foreground/15 bg-foreground/5 text-muted-foreground"
                  }
                >
                  {role === "AI/ML" ? "AI model" : "No AI"}
                </Badge>
              )}
            </DialogTitle>
            <DialogDescription className="mt-0.5 text-sm">{stepDescription(type)}</DialogDescription>
          </div>
        </div>

        <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
          <div className="grid gap-x-9 gap-y-6 p-7 md:grid-cols-[1fr_1.1fr]">
            <div>
              <AnalyticPicture type={type} className="overflow-hidden rounded-xl border border-border" />
              <p className="mt-5 text-sm leading-relaxed text-foreground">{note}</p>
              {description && <p className="mt-3 text-sm leading-relaxed text-muted-foreground">{description}</p>}
              {service && (
                <Link
                  href={`/docs/analytics#${service}`}
                  className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
                >
                  Documentation <ArrowRight className="size-3.5" />
                </Link>
              )}
            </div>
            <dl className="divide-y divide-border/60 border-y border-border/60 md:self-start">
              {facts.map(({ label, value }) => (
                <Fact key={label} label={label}>
                  {value}
                </Fact>
              ))}
              {speed && status && (
                <Fact label="Speed">
                  {speed}, {status.isTimed ? "measured on this computer" : "measured on another computer"}
                </Fact>
              )}
              {tech && <Fact label={role === "AI/ML" ? "Model" : "Method"}>{tech}</Fact>}
              {!!reads && reads.filetypeGroups.length + reads.filetypes.length > 0 && (
                <Fact label="Reads">
                  <span className="flex flex-wrap gap-x-4 gap-y-1">
                    {reads.filetypeGroups.map((group) => (
                      <span key={group} className="inline-flex items-center gap-1.5">
                        <FiletypeGroupIcon filetypeGroup={group} className="size-3.5 text-muted-foreground" />
                        {filetypeGroupLabel(group)}
                      </span>
                    ))}
                    {reads.filetypes.length > 0 && <span>{reads.filetypes.map(filetypeLabel).join(", ")}</span>}
                  </span>
                </Fact>
              )}
              {places.includes(type) && (
                <Fact label="Dependencies">
                  {needs.length > 0 ? (
                    <>
                      {links(needs, ", then ")}
                      {neededFor && `, which ${neededFor}`}
                    </>
                  ) : (
                    "None: it runs on its own"
                  )}
                </Fact>
              )}
              {waitsFor.length > 0 && (
                <Fact label="Runs after">
                  {waitsFor.map((other) => (
                    <p key={other} className="not-first:mt-1.5">
                      {links([other])}, if you run both: {metaFor(other).addsForLater}
                    </p>
                  ))}
                </Fact>
              )}
              {usedBy.length > 0 && <Fact label="Used by">{links(usedBy)}</Fact>}
              {engines?.length === 1 && (
                <>
                  <Fact label="Good at">{engines[0].useFor}</Fact>
                  <Fact label="Weaker at">{engines[0].weakerOn}</Fact>
                </>
              )}
            </dl>
          </div>
          {settings.length > 0 && (
            <section aria-label="What you can change" className="border-t border-border px-7 py-6">
              <SectionLabel>What you can change</SectionLabel>
              <p className="mt-1 text-xs text-muted-foreground">
                In its settings, beside its name in the list, before it runs. Most datasets need no change.
              </p>
              <dl className="mt-3 divide-y divide-border/60 rounded-lg border border-border">
                {settings.map((param) => (
                  <div key={param.key} className="grid gap-x-6 gap-y-1 px-4 py-3 md:grid-cols-[15rem_minmax(0,1fr)]">
                    <dt className="text-sm text-foreground">
                      {param.key === "filetypeGroups" ? "Kinds of file" : param.label}
                      <span className="mt-0.5 block text-xs text-muted-foreground">Normally: {defaultText(param)}</span>
                    </dt>
                    <dd className="text-sm leading-relaxed text-muted-foreground">{param.info}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          {schema && (
            <section aria-label="What it saves" className="border-t border-border px-7 py-6">
              <div className="mb-3 flex items-baseline justify-between gap-4">
                <SectionLabel>
                  What it saves: <span className="text-foreground normal-case">{displayName(schema)}</span>
                </SectionLabel>
                <Link
                  href={`/docs/schemas?schema=${schema}`}
                  className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                >
                  Every schema <ArrowRight className="size-3" />
                </Link>
              </div>
              <SavedFields schema={schema} />
            </section>
          )}
        </div>

        <div className="flex h-15 shrink-0 items-center gap-1 border-t border-border bg-muted/40 px-5">
          {(
            [
              ["Previous", previous, ChevronLeft],
              ["Next", next, ChevronRight],
            ] as const
          ).map(([name, to, Arrow]) => (
            <Button
              key={name}
              variant="ghost"
              size="icon-sm"
              aria-label={`${name} analytic`}
              title={to && stepLabel(to)}
              disabled={!to}
              onClick={() => to && open(to)}
            >
              <Arrow />
            </Button>
          ))}
          <span className="ml-1 text-xs text-muted-foreground tabular-nums">
            {position + 1} of {order.length}
          </span>
          <span className="ml-auto text-sm text-muted-foreground">{action}</span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
