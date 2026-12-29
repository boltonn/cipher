"use client";

import { Button } from "@/components/ui/button";
import { NumberStepper } from "@/components/ui/number-stepper";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { EnrichmentEstimate, EstimateAssumptions } from "@/features/datasets/request-types";
import { useStartStatus } from "@/features/start/hooks/use-start";
import { assume, describeComputer, stepLabel } from "@/features/start/utils";
import { Info, RotateCcw } from "lucide-react";

/** The analytics that read every image, or look among them. */
const IMAGE_READERS = [
  "imageEmbedding",
  "ocr",
  "exifLocation",
  "faceDetection",
  "plateDetection",
  "identityDocument",
  "emblemDetection",
];

const listed = new Intl.ListFormat("en", { type: "conjunction" });
const namesOf = (types: string[]) => listed.format(types.map(stepLabel));

interface Assumed {
  key: keyof EstimateAssumptions;
  label: string;
  /** A share of what the label names; otherwise a number in each. */
  isShare?: boolean;
}

/** One thing that isn't known at the start: what is taken for it, and which analytics that gives more to do. */
interface Factor {
  title: string;
  isShown: boolean;
  assumed: Assumed[];
  effect: string;
}

/** How the time is worked out, and the numbers taken for what only some of the analytics can find out. */
export function TimeFactors({
  chosen,
  hasAttachments,
  picksOcrImages,
  usual,
  assumed,
  onChange,
}: {
  chosen: EnrichmentEstimate[];
  /** Files attached to emails are still to be saved. */
  hasAttachments: boolean;
  /** OCR reads only the images that image embedding says show text. */
  picksOcrImages: boolean;
  usual: EstimateAssumptions;
  /** What the user changed. */
  assumed: Partial<EstimateAssumptions>;
  onChange: (assumed: Partial<EstimateAssumptions>) => void;
}) {
  const { data: status } = useStartStatus();
  const byType = new Map(chosen.map((it) => [it.enrichmentType, it]));
  const chosenOf = (types: string[]) => types.filter((type) => byType.has(type));
  const imageReaders = chosenOf(IMAGE_READERS);
  const faceReaders = chosenOf(["faceMatching", "faceClustering"]);
  const addsImages = byType.has("imageExtraction") && imageReaders.length > 0;
  /** The files it reads are still to be picked out, or more are to come. */
  const isUncounted = (type: string) =>
    byType.has(type) && (addsImages || hasAttachments || !byType.get(type)?.eligible.isCounted);

  const factors: Factor[] = [
    {
      title: "Attachments",
      isShown: hasAttachments,
      assumed: [
        { key: "emailsWithAttachments", label: "Emails with attachments", isShare: true },
        { key: "attachmentsPerEmail", label: "Attachments in each" },
      ],
      effect: "Text extraction saves them as files, which the analytics after it then process too.",
    },
    {
      title: "Images in documents",
      isShown: addsImages,
      assumed: [
        { key: "documentsWithImages", label: "Documents that contain images", isShare: true },
        { key: "imagesPerDocument", label: "Images in each" },
      ],
      effect: `Images in documents extracts them, which adds to the images for ${namesOf(imageReaders)}.`,
    },
    {
      title: "Text in images",
      isShown: byType.has("imageEmbedding") && byType.has("ocr") && picksOcrImages,
      assumed: [{ key: "imagesWithText", label: "Images that show text", isShare: true }],
      effect:
        "Image embedding picks them out and OCR reads only those. The text OCR finds is then processed by the text analytics.",
    },
    {
      title: "Faces",
      isShown: byType.has("faceDetection") && faceReaders.length > 0,
      assumed: [
        { key: "imagesWithFaces", label: "Images that show a face", isShare: true },
        { key: "facesPerImage", label: "Faces in each" },
      ],
      effect: `Face detection finds them, and ${namesOf(faceReaders)} ${faceReaders.length > 1 ? "compare" : "compares"} every one.`,
    },
    {
      title: "Identity documents",
      isShown: isUncounted("identityDocument"),
      assumed: [
        { key: "identityDocuments", label: "Images and PDFs that look like an identity document", isShare: true },
      ],
      effect: `Image embedding picks them out, and ${stepLabel("identityDocument")} reads only those.`,
    },
    {
      title: "Emblems",
      isShown: isUncounted("emblemDetection"),
      assumed: [{ key: "imagesWithEmblem", label: "Images that look like an emblem", isShare: true }],
      effect: `Image embedding picks them out, and ${stepLabel("emblemDetection")} reads only those.${
        byType.has("emblemMatching") ? ` ${stepLabel("emblemMatching")} then compares each emblem found.` : ""
      }`,
    },
  ];
  const shown = factors.filter((factor) => factor.isShown);
  const { gpu, processor, memory } = describeComputer(status?.computer ?? "");
  const hardware = [gpu, processor, memory].filter(Boolean).join(", ");

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="link" className="h-auto gap-1.5 p-0 text-xs">
          <Info className="size-3.5" /> Estimate methodology
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" side="top" className="max-h-[75vh] w-xl max-w-[90vw] overflow-y-auto px-6 py-5">
        <h2 className="text-sm font-semibold text-foreground">Estimate methodology</h2>
        <div className="mt-2 space-y-2 text-xs leading-relaxed text-muted-foreground">
          <p>
            Each analytic&apos;s time is the amount it has to process divided by its speed in past runs on this computer
            {hardware && ` (${hardware})`}, plus the time to load its models. The system check counts as a past run. One
            analytic runs on the processor while another runs on the graphics card, so the total is less than the sum.
          </p>
          {shown.length > 0 && (
            <p>
              Some analytics generate more data for other analytics to process as they go, so the full amount can&apos;t
              be known at the start. For those, the estimate uses the typical values below, measured on an earlier
              dataset of about 34,500 files, mostly emails and their attachments. Adjust them if you know your files
              differ. They change the estimate, not the results.
            </p>
          )}
        </div>
        {shown.length > 0 && (
          <ul className="mt-4 divide-y divide-border/60 border-t border-border/60">
            {shown.map(({ title, assumed: values, effect }) => (
              <li key={title} className="py-3">
                {values.map(({ key, label, isShare }) => (
                  <div key={key} className="flex min-h-8 items-center justify-between gap-4 text-sm text-foreground">
                    {label}
                    <span className="flex shrink-0 items-center gap-2">
                      {assumed[key] !== undefined && (
                        <button
                          type="button"
                          aria-label={`Reset ${label}`}
                          title="Back to the typical value"
                          onClick={() => onChange(assume(assumed, key, undefined))}
                          className="text-muted-foreground hover:text-foreground"
                        >
                          <RotateCcw className="size-3" />
                        </button>
                      )}
                      <NumberStepper
                        label={label}
                        value={isShare ? Math.round((assumed[key] ?? usual[key]) * 100) : (assumed[key] ?? usual[key])}
                        min={0}
                        max={100}
                        unit={isShare ? "%" : undefined}
                        onCommit={(value) => onChange(assume(assumed, key, isShare ? value / 100 : value))}
                      />
                    </span>
                  </div>
                ))}
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{effect}</p>
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}
