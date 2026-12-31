"use client";

import { PageHeader } from "@/components/page-header";
import { EmptyState } from "@/components/empty-state";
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
import type { LargeFiles } from "@/features/runs/utils";
import { AnalyticInfo } from "@/features/start/components/analytic-info";
import { AnalyticList, AnalyticRow } from "@/features/start/components/analytic-row";
import { FileFilter } from "@/features/start/components/file-filter";
import { StartPage } from "@/features/start/components/start-page";
import { TimeEstimate } from "@/features/start/components/time-estimate";
import { TimeFactors } from "@/features/start/components/time-factors";
import {
  amountToRead,
  analyticCount,
  ASSUMED_SHARE,
  assume,
  estimateRequest,
  fileCount,
  isUncounted,
  runnable,
  STAGING_STEPS,
  stepLabel,
  stepsToQueue,
  tickedAtFirst,
  timeText,
  toggleAnalytic,
  typesText,
  type Choices,
} from "@/features/start/utils";
import { cn, formatBytes } from "@/lib/utils";
import { FileX2, Check, Loader2, Play, SlidersHorizontal, Timer } from "lucide-react";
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
  lastFiles,
  left,
  choices,
  onChoices,
  onStarted,
  onCancel,
}: {
  dataset: Dataset;
  stats: DatasetStatsResponse;
  /** The only files the last ones were let read. */
  lastFiles: FiletypeSelection | null;
  /** Large files no analytic reads, to hash after these. */
  left: LargeFiles | null;
  choices: Choices;
  onChoices: (choices: Choices) => void;
  onStarted: () => void;
  /** Back to what has run already; absent when nothing has. */
  onCancel?: () => void;
}) {
  const files = choices.files === undefined ? lastFiles : choices.files;
  const isNothingTicked = !!files && !files.filetypeGroups.length && !files.filetypes.length;
  const estimatesQuery = useEnrichmentEstimates(dataset.id, {
    ...estimateRequest(choices),
    filetypeSelection: isNothingTicked ? null : files,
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
        <p>
          They run in this order, up to two at a time. Nothing starts until you press Run.
          {left &&
            ` ${fileCount(left.count)} that no analytic reads (${typesText(left.byFiletype)}, ${formatBytes(left.bytes)}) ${left.count === 1 ? "is" : "are"} hashed after them.`}
        </p>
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

  const { defaultFiles, runsAfter, dependencies: always, assumptions: usual } = configQuery.data;
  const rows = estimatesQuery.data.items
    .filter((it) => !STAGING_STEPS.has(typeOf(it)))
    .toSorted((a, b) => Number(isOnDemand(a)) - Number(isOnDemand(b)));
  const byType = new Map(rows.map((it) => [typeOf(it), it]));
  const alwaysNeeds = (type: string) => (always[type] ?? []).filter((other) => byType.has(other));
  const isEmpty = (it: EnrichmentEstimate) => !hasWork(it);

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
      !!defaultFiles[type]?.filetypes.length ||
      alwaysNeeds(type).some(canReadAttachments));
  const attachmentsOnly = new Set(
    rows
      .filter((it) => isEmpty(it) || it.eligible.unitCount === it.eligible.expectedUnits)
      .map(typeOf)
      .filter(canReadAttachments)
  );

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
  const offered = rows.filter(isOffered);
  const offeredTypes = new Set(offered.map(typeOf));
  const shown = rows.filter((it) => isOffered(it) || isDone(it));
  const absent = rows.filter((it) => !shown.includes(it));
  const suggested = tickedAtFirst(offered);
  const offer = { offered: offeredTypes, dependencies };
  const chosen = runnable(choices.picked ?? suggested, offer);
  const selected = isNothingTicked ? [] : offered.filter((it) => chosen.has(typeOf(it)));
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
        steps: stepsToQueue(selected.map(typeOf), choices.options, !!left),
      },
      { onSuccess: onStarted }
    );

  const timeOf = (it: EnrichmentEstimate) => {
    if (isDone(it)) return "Done";
    if (isUncounted(it) || isEmpty(it)) return "Varies";
    return it.estimateSeconds === null ? "Not timed yet" : timeText(it.lowSeconds ?? 0, it.highSeconds ?? 0);
  };
  const amountOf = (it: EnrichmentEstimate) => {
    if (attachmentsOnly.has(typeOf(it)) && isEmpty(it)) return "Attachments";
    if (scansOnly.has(typeOf(it)) && isEmpty(it)) return "Text OCR finds";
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
    const share = it.eligible.isCounted ? undefined : ASSUMED_SHARE[type];
    return (
      <div className="animate-in px-5 pt-1.5 pb-4 duration-200 fade-in-0 slide-in-from-top-1 @3xl:pl-[17.75rem]">
        <div className="max-w-lg rounded-xl border border-border bg-card px-5 py-4">
          <AnalyticSettings
            type={type}
            values={choices.options[type] ?? {}}
            filetypes={stats.byFiletype}
            readable={filesToChoose(type, defaultFiles[type], stats.byFiletype)}
            onChange={(options) => onChoices({ ...choices, options: { ...choices.options, [type]: options } })}
            guess={share && choices.assumptions[share]}
            assumed={share && usual[share]}
            onGuess={
              share && ((guess) => onChoices({ ...choices, assumptions: assume(choices.assumptions, share, guess) }))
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
    const isChanged =
      Object.keys(choices.options[type] ?? {}).length > 0 || choices.assumptions[ASSUMED_SHARE[type]] !== undefined;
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
            value: isEmpty(it)
              ? attachmentsOnly.has(type)
                ? "Files attached to emails, once Text extraction has opened those"
                : scansOnly.has(type)
                  ? "The text OCR finds in images and scans"
                  : "Nothing for it to read"
              : eligible.assumedUnits !== null
                ? `${amountToRead(eligible)}, assuming ${Math.round((choices.assumptions[ASSUMED_SHARE[type]] ?? usual[ASSUMED_SHARE[type]]) * 100)}% look like one`
                : eligible.expectedUnits
                  ? `${amountToRead(eligible)}, counting those other analytics are expected to add`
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
            factors={
              <TimeFactors
                chosen={selected}
                hasAttachments={hasUnopenedEmails && chosen.has(TEXT_EXTRACTION)}
                picksOcrImages={isOcrPickingImages}
                usual={usual}
                assumed={choices.assumptions}
                onChange={(assumptions) => onChoices({ ...choices, assumptions })}
              />
            }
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
      {isNothingTicked ? (
        <EmptyState icon={FileX2} title="No file types are ticked" body="Tick the ones to read under File types." />
      ) : (
        <>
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
        </>
      )}
      {openInfo && info(openInfo)}
    </StartPage>
  );
}
