"use client";

import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { useEnrichmentConfig, useEnrichmentEstimates } from "@/features/datasets/api";
import { AnalyticSettings, filesToChoose, isRead } from "@/features/datasets/components/analytic-settings";
import { DatasetBreadcrumb } from "@/features/datasets/components/dataset-breadcrumb";
import { metaFor } from "@/features/datasets/enrichment-steps";
import {
  hasSettings,
  hasWork,
  readsScans,
  type EnrichmentEstimate,
  type FiletypeSelection,
} from "@/features/datasets/request-types";
import type { Dataset, DatasetStatsResponse } from "@/features/datasets/types";
import { useRunPlanActions } from "@/features/runs/hooks/use-run-plans";
import { AnalyticInfo } from "@/features/start/components/analytic-info";
import { AnalyticList, AnalyticRow } from "@/features/start/components/analytic-row";
import { FileFilter } from "@/features/start/components/file-filter";
import { StartPage } from "@/features/start/components/start-page";
import { TimeEstimate } from "@/features/start/components/time-estimate";
import {
  amountToRead,
  analyticCount,
  fileCount,
  isLeftEmpty,
  isUncounted,
  runnable,
  STAGING_STEPS,
  stepLabel,
  stepsToEstimate,
  stepsToQueue,
  tickedAtFirst,
  timeText,
  toggleAnalytic,
  type Choices,
} from "@/features/start/utils";
import { cn, formatBytes } from "@/lib/utils";
import { Check, Loader2, Play, SlidersHorizontal, Timer } from "lucide-react";
import { Fragment, useState } from "react";

const TEXT_EXTRACTION = "textExtraction";
const IMAGE_EMBEDDING = "imageEmbedding";
const OCR = "ocr";
const typeOf = (it: EnrichmentEstimate) => it.enrichmentType;
const isDone = (it: EnrichmentEstimate) => it.progress >= 0.999;
const isOnDemand = (it: EnrichmentEstimate) => !!metaFor(typeOf(it)).isOnDemand;

/** What to run on a dataset's files, with the time each takes here. Nothing starts before its button is pressed. */
export function ChooseAnalytics({
  dataset,
  stats,
  completed,
  lastFiles,
  choices,
  onChoices,
  onStarted,
  onCancel,
}: {
  dataset: Dataset;
  stats: DatasetStatsResponse;
  /** The analytics that have run on these files before. */
  completed: ReadonlySet<string>;
  /** The only files the last ones were let read. */
  lastFiles: FiletypeSelection | null;
  choices: Choices;
  onChoices: (choices: Choices) => void;
  onStarted: () => void;
  /** Back to what has run already; absent when nothing has. */
  onCancel?: () => void;
}) {
  const isOcrPlanned = choices.picked?.has(OCR) ?? true;
  const files = choices.files === undefined ? lastFiles : choices.files;
  const estimatesQuery = useEnrichmentEstimates(dataset.id, {
    steps: stepsToEstimate(choices),
    isOcrPlanned,
    filetypeSelection: files,
  });
  const configQuery = useEnrichmentConfig();
  const { create } = useRunPlanActions();
  const [settingsOf, setSettingsOf] = useState<string | null>(null);
  const [infoOf, setInfoOf] = useState<string | null>(null);

  const page = {
    step: onCancel ? undefined : ("analytics" as const),
    outcomes: { files: dataset.name, staging: fileCount(stats.totalFiles) },
    title: "Choose analytics",
    description: (
      <>
        <p className="text-foreground tabular-nums">
          <span className="font-medium">{dataset.name}</span> · {fileCount(stats.totalFiles)} ·{" "}
          {formatBytes(stats.totalSizeBytes)}
        </p>
        <p>They run in this order, up to two at a time. Nothing starts until you press Run.</p>
      </>
    ),
  };
  const header = onCancel && (
    <PageHeader>
      <DatasetBreadcrumb dataset={dataset} title="Analytics" />
    </PageHeader>
  );

  if (estimatesQuery.isError || configQuery.isError) {
    return (
      <StartPage {...page}>
        {header}
        <PageError
          onRetry={() => {
            estimatesQuery.refetch();
            configQuery.refetch();
          }}
        />
      </StartPage>
    );
  }
  if (!estimatesQuery.data || !configQuery.data) {
    return (
      <StartPage {...page}>
        {header}
        <PageLoading icon={Timer} label="Estimating times…" className="py-24" />
      </StartPage>
    );
  }

  const { defaultFiles, runsAfter, dependencies: always } = configQuery.data;
  const rows = estimatesQuery.data.items
    .filter((it) => !STAGING_STEPS.has(typeOf(it)))
    .toSorted((a, b) => Number(isOnDemand(a)) - Number(isOnDemand(b)));
  const byType = new Map(rows.map((it) => [typeOf(it), it]));
  const alwaysNeeds = (type: string) => (always[type] ?? []).filter((other) => byType.has(other));
  const isEmpty = (it: EnrichmentEstimate) =>
    !hasWork(it) ||
    isLeftEmpty(
      it,
      alwaysNeeds(typeOf(it)).map((other) => byType.get(other))
    );

  /** Text extraction saves the files attached to emails, for every analytic after it: until then they aren't counted. */
  const textExtraction = byType.get(TEXT_EXTRACTION);
  const hasUnopenedEmails =
    !!textExtraction &&
    hasWork(textExtraction) &&
    !isDone(textExtraction) &&
    stats.byFiletypeGroup.some((item) => item.filetype === "email");
  const canReadAttachments = (type: string): boolean =>
    hasUnopenedEmails &&
    type !== TEXT_EXTRACTION &&
    (!!defaultFiles[type]?.filetypeGroups.some((group) => group !== "email") ||
      alwaysNeeds(type).some(canReadAttachments));
  const attachmentsOnly = new Set(rows.filter((it) => isEmpty(it) && canReadAttachments(typeOf(it))).map(typeOf));

  /** With nothing but photos and scans to read, a text analytic depends on OCR. Otherwise it only waits for it. */
  const ocr = byType.get(OCR);
  const isOcrOffered = !!ocr && hasWork(ocr) && !isDone(ocr);
  const readsOcrText = (type: string) => !!runsAfter[type]?.includes(OCR) && readsScans(type, choices.options[type]);
  const scansOnly = new Set(
    rows
      .filter((it) => isOcrOffered && !attachmentsOnly.has(typeOf(it)) && readsOcrText(typeOf(it)))
      .filter((it) => isEmpty(it) || it.eligible.certainUnits === 0)
      .map(typeOf)
  );
  /** OCR takes the images with text from image embedding. */
  const isOcrPickingImages = !choices.options[OCR]?.allImages;
  const hasPdfs = hasUnopenedEmails || stats.byFiletype.some((item) => item.filetype === "pdf");
  const needsHere = (type: string): string[] => {
    if (attachmentsOnly.has(type)) return [TEXT_EXTRACTION];
    if (scansOnly.has(type) && !alwaysNeeds(type).some((other) => scansOnly.has(other))) return [OCR];
    return type === OCR && isOcrPickingImages && !hasPdfs ? [IMAGE_EMBEDDING] : [];
  };
  /** What each needs for these files: nothing that has nothing to read itself. */
  const dependencies = Object.fromEntries(
    rows
      .map(typeOf)
      .map((type) => [
        type,
        [
          ...new Set([
            ...alwaysNeeds(type).filter((other) => !isEmpty(byType.get(other)!) || attachmentsOnly.has(other)),
            ...alwaysNeeds(type).filter((other) => scansOnly.has(other)),
            ...needsHere(type),
          ]),
        ],
      ])
  );

  const isOffered = (it: EnrichmentEstimate) =>
    (!isEmpty(it) || attachmentsOnly.has(typeOf(it)) || scansOnly.has(typeOf(it))) && !isDone(it);
  /** How much is left can't be told, only that it has run: offered again, but not ticked. */
  const isRepeat = (it: EnrichmentEstimate) => !it.eligible.estimable && completed.has(typeOf(it));
  const offered = rows.filter(isOffered);
  const offeredTypes = new Set(offered.map(typeOf));
  const shown = rows.filter((it) => isOffered(it) || isDone(it));
  const absent = rows.filter((it) => !shown.includes(it));
  const suggested = tickedAtFirst(offered.filter((it) => !isRepeat(it)));
  const offer = { offered: offeredTypes, dependencies };
  const chosen = runnable(choices.picked ?? suggested, offer);
  const selected = offered.filter((it) => chosen.has(typeOf(it)));
  const isOcrLeftOut = isOcrOffered && !chosen.has(OCR);
  const isOcrWithoutImages = isOcrPickingImages && offeredTypes.has(IMAGE_EMBEDDING) && !chosen.has(IMAGE_EMBEDDING);

  const pick = (picked: ReadonlySet<string>) => onChoices({ ...choices, picked });
  const toggle = (type: string) => pick(toggleAnalytic(choices.picked ?? suggested, type, offer));
  const isAll = suggested.size > 0 && [...suggested].every((type) => chosen.has(type));
  const start = () =>
    create.mutate(
      {
        datasetId: dataset.id,
        note: "Guided start",
        filetypeSelection: files,
        steps: stepsToQueue(selected.map(typeOf), choices.options),
      },
      { onSuccess: onStarted }
    );

  const isVarying = (it: EnrichmentEstimate) => attachmentsOnly.has(typeOf(it)) || isUncounted(it) || isEmpty(it);
  const timeOf = (it: EnrichmentEstimate) => {
    if (isDone(it) || isRepeat(it)) return "Done";
    if (isVarying(it)) return "Varies";
    return it.estimateSeconds === null ? "Not timed yet" : timeText(it.lowSeconds ?? 0, it.highSeconds ?? 0);
  };
  const amountOf = (it: EnrichmentEstimate) => {
    if (attachmentsOnly.has(typeOf(it))) return "Attachments";
    if (scansOnly.has(typeOf(it)) && isEmpty(it)) return "Text OCR finds";
    if (!it.eligible.estimable) return "What it finds";
    return it.eligible.unitCount > 0 ? amountToRead(it.eligible) : "Not counted yet";
  };
  const aboutOf = (it: EnrichmentEstimate) => {
    const type = typeOf(it);
    if (type === OCR && isOcrWithoutImages && chosen.has(OCR)) return "Scans only: photos need Image embedding.";
    if (it.leftOutBy.length && !isDone(it)) return `Only the files ${it.leftOutBy.map(stepLabel).join(" and ")} read.`;
    const missing = (dependencies[type] ?? []).filter((other) => offeredTypes.has(other) && !chosen.has(other));
    return [
      isOffered(it) && missing.length > 0 && `Needs ${missing.map(stepLabel).join(" and ")}.`,
      metaFor(type).description,
      isOnDemand(it) && "Also on demand.",
    ]
      .filter(Boolean)
      .join(" ");
  };

  const settings = (it: EnrichmentEstimate) => {
    const type = typeOf(it);
    const canGuess = it.eligible.estimable && !it.eligible.isCounted && type !== OCR;
    return (
      <div className="animate-in px-5 pt-1.5 pb-4 duration-200 fade-in-0 slide-in-from-top-1 @3xl:pl-[17.75rem]">
        <div className="max-w-lg rounded-xl border border-border bg-card px-5 py-4">
          <AnalyticSettings
            type={type}
            values={choices.options[type] ?? {}}
            filetypes={stats.byFiletype}
            readable={filesToChoose(type, defaultFiles[type], stats.byFiletype)}
            onChange={(options) => onChoices({ ...choices, options: { ...choices.options, [type]: options } })}
            guess={choices.shares[type]}
            onGuess={
              canGuess
                ? (guess) => {
                    const { [type]: _, ...shares } = choices.shares;
                    onChoices({ ...choices, shares: guess === undefined ? shares : { ...shares, [type]: guess } });
                  }
                : undefined
            }
          />
        </div>
      </div>
    );
  };

  const row = (it: EnrichmentEstimate) => {
    const type = typeOf(it);
    const isPast = isDone(it);
    const isChosen = chosen.has(type);
    const isChanged = Object.keys(choices.options[type] ?? {}).length > 0 || choices.shares[type] !== undefined;
    const isOpen = settingsOf === type;
    const canSet = hasSettings(type) || filesToChoose(type, defaultFiles[type], stats.byFiletype).length > 0;
    return (
      <AnalyticRow
        key={type}
        type={type}
        isOn={isPast || isChosen}
        lead={
          isPast ? (
            <Check className="size-4 text-primary" aria-label="Already run" />
          ) : (
            <Checkbox aria-label={`Run ${stepLabel(type)}`} checked={isChosen} onCheckedChange={() => toggle(type)} />
          )
        }
        about={aboutOf(it)}
        amount={amountOf(it)}
        time={timeOf(it)}
        onToggle={isPast ? undefined : () => toggle(type)}
        onInfo={() => setInfoOf(type)}
        actions={
          !isPast &&
          canSet && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Settings of ${stepLabel(type)}`}
              title={isChanged ? "Settings (changed)" : "Settings"}
              aria-expanded={isOpen}
              onClick={() => setSettingsOf(isOpen ? null : type)}
              className={cn(
                "relative text-muted-foreground",
                (isOpen || isChanged) && "text-primary hover:text-primary",
                isOpen && "bg-primary/10"
              )}
            >
              <SlidersHorizontal className="size-4" />
              {isChanged && <span className="absolute top-1 right-1 size-1.5 rounded-full bg-primary" />}
            </Button>
          )
        }
      >
        {isOpen && !isPast && settings(it)}
      </AnalyticRow>
    );
  };

  const info = (it: EnrichmentEstimate) => {
    const type = typeOf(it);
    const { eligible } = it;
    return (
      <AnalyticInfo
        type={type}
        order={[...shown, ...absent].map(typeOf)}
        dependencies={dependencies}
        facts={[
          {
            label: "In this dataset",
            value: attachmentsOnly.has(type)
              ? "Files attached to emails, once Text extraction has opened those"
              : isEmpty(it)
                ? scansOnly.has(type)
                  ? "The text OCR finds in images and scans"
                  : "Nothing for it to read"
                : !eligible.estimable
                  ? "Whatever the analytic it needs finds"
                  : eligible.assumedUnits !== null
                    ? `${amountToRead(eligible)}, by your guess`
                    : (eligible.note ?? amountToRead(eligible)),
          },
          ...(isOffered(it) ? [{ label: "Time", value: timeOf(it) }] : []),
          ...(isOcrOffered && readsOcrText(type)
            ? [
                {
                  label: "Scanned pages",
                  value: chosen.has(OCR)
                    ? "Waits for OCR, so the text in scans and photos is included"
                    : `Left out while OCR is off${ocr.eligible.note ? `: ${ocr.eligible.note}` : ""}`,
                },
              ]
            : []),
        ]}
        action={
          isOffered(it) ? (
            <label className="flex items-center gap-2.5 font-medium text-foreground">
              <Checkbox checked={chosen.has(type)} onCheckedChange={() => toggle(type)} /> Run this analytic
            </label>
          ) : isDone(it) ? (
            "Already run on these files"
          ) : (
            "Nothing to run it on here"
          )
        }
        onOpen={setInfoOf}
        onClose={() => setInfoOf(null)}
      />
    );
  };
  const openInfo = infoOf ? byType.get(infoOf) : undefined;

  return (
    <StartPage
      {...page}
      actions={
        <FileFilter
          files={files}
          filetypes={stats.byFiletype.filter((item) =>
            Object.values(defaultFiles).some((reads) => isRead(reads, item))
          )}
          onChange={(next) => onChoices({ ...choices, files: next })}
        />
      }
      footer={
        <>
          <TimeEstimate
            estimates={selected}
            config={configQuery.data}
            hasSelected={selected.length > 0}
            dateGenerated={estimatesQuery.data.dateGenerated}
            isAnyVarying={selected.some(isVarying)}
            hasAttachments={hasUnopenedEmails && chosen.has(TEXT_EXTRACTION)}
            withoutScans={
              isOcrLeftOut && selected.some((it) => readsScans(typeOf(it), choices.options[typeOf(it)]))
                ? (ocr?.eligible.note ?? undefined)
                : undefined
            }
          />
          {onCancel && (
            <Button variant="outline" className="h-10 px-5" onClick={onCancel}>
              Cancel
            </Button>
          )}
          <Button className="h-10 min-w-44 px-5" onClick={start} disabled={!selected.length || create.isPending}>
            {create.isPending ? <Loader2 className="animate-spin" /> : <Play className="fill-current" />}
            {selected.length ? `Run ${analyticCount(selected.length, selected.length)}` : "Run"}
          </Button>
        </>
      }
    >
      {header}
      <AnalyticList
        label="Analytics"
        headings={["What it does", "To read", "Time"]}
        lead={
          offered.length > 0 && (
            <Checkbox
              aria-label="Select all"
              title={isAll ? "Select none" : "Select all"}
              checked={isAll || (selected.length > 0 && "indeterminate")}
              onCheckedChange={() => pick(isAll ? new Set() : new Set([...chosen, ...suggested]))}
            />
          )
        }
      >
        {shown.map(row)}
      </AnalyticList>
      {absent.length > 0 && (
        <p className="mt-4 px-5 text-xs leading-relaxed text-muted-foreground">
          Nothing {files ? "among these file types" : "here"} for{" "}
          {absent.map((it, index) => (
            <Fragment key={typeOf(it)}>
              {index > 0 && ", "}
              <button
                type="button"
                className="hover:text-foreground hover:underline"
                onClick={() => setInfoOf(typeOf(it))}
              >
                {stepLabel(typeOf(it))}
              </button>
            </Fragment>
          ))}
          .
        </p>
      )}
      {openInfo && info(openInfo)}
    </StartPage>
  );
}
