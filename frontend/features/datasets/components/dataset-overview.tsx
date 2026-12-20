"use client";

import { ImageThumb } from "@/features/global-search/components/image-thumb";
import { TimeHistogram } from "@/features/global-search/components/time-histogram";
import { handOff } from "@/features/global-search/handoff";
import { ImageViewerDialog } from "@/features/images/components/image-viewer-dialog";
import type { SearchFilters } from "@/features/search/types";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useDatasetProfile } from "../api";
import type { ProfileEntity } from "../types";

function Section({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={className}>
      <h2 className="mb-2 text-xs font-medium text-muted-foreground">{title}</h2>
      {children}
    </section>
  );
}

/** Each name opens its entity page; its count opens the files that mention it. */
function RankedList({
  entities,
  onOpenFiles,
}: {
  entities: ProfileEntity[];
  onOpenFiles: (entity: ProfileEntity) => void;
}) {
  if (entities.length === 0) return <p className="text-sm text-muted-foreground">None found yet.</p>;
  return (
    <ol className="space-y-0.5">
      {entities.map((entity) => (
        <li key={entity.entityId} className="flex items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-muted">
          <Link
            href={`/entities/${entity.entityId}`}
            className="min-w-0 flex-1 truncate text-foreground hover:underline"
          >
            {entity.displayName}
          </Link>
          <button
            type="button"
            onClick={() => onOpenFiles(entity)}
            className="shrink-0 text-xs text-primary hover:underline"
          >
            {entity.files.toLocaleString()} {entity.files === 1 ? "file" : "files"}
          </button>
        </li>
      ))}
    </ol>
  );
}

/** What a dataset contains: when, who, where, who emails whom. Counts open the matching files in text search. */
export function DatasetOverview({ datasetId }: { datasetId: string }) {
  const router = useRouter();
  const { data: profile } = useDatasetProfile([datasetId]);
  const [openImage, setOpenImage] = useState<number | null>(null);
  if (!profile || profile.fileCount === 0 || profile.unprofiledDatasetIds.length > 0) return null;

  const openFiles = (filters: SearchFilters) => {
    handOff({ target: "text", query: "", chunkSearch: { mode: "keyword", filters, datasetIds: [datasetId] } });
    router.push("/search/text");
  };
  const openMentions = (entity: ProfileEntity) => openFiles({ entityIds: [entity.entityId] });
  const imageIds = profile.imageSampleIds;

  return (
    <div className="mt-4 space-y-6 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
      {profile.dateHistogram.length > 0 && (
        <Section title="When files were sent or written — click a bar to open them">
          <TimeHistogram
            height={128}
            months={profile.dateHistogram}
            onSelect={(bin) => openFiles({ dateFrom: bin.dateFrom, dateTo: bin.dateTo })}
          />
        </Section>
      )}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-4">
        <Section title="People & organizations (newsletters excluded)">
          <RankedList entities={profile.topPeopleOrgs.slice(0, 10)} onOpenFiles={openMentions} />
        </Section>
        <Section title="Email addresses, phones & other identifiers">
          <RankedList entities={profile.topSelectors.slice(0, 10)} onOpenFiles={openMentions} />
        </Section>
        <Section title="Places">
          <RankedList entities={profile.topPlaces.slice(0, 10)} onOpenFiles={openMentions} />
        </Section>
        <Section title="Who emails whom">
          {profile.topCorrespondents.length === 0 ? (
            <p className="text-sm text-muted-foreground">No email traffic found.</p>
          ) : (
            <ol className="space-y-0.5">
              {profile.topCorrespondents.slice(0, 10).map((edge) => (
                <li key={`${edge.srcEntityId}-${edge.dstEntityId}`}>
                  <button
                    type="button"
                    onClick={() => openFiles({ sentFrom: [edge.srcEntityId], sentTo: [edge.dstEntityId] })}
                    title={`Emails from ${edge.srcName} to ${edge.dstName}`}
                    className="flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-sm hover:bg-muted"
                  >
                    <span className="min-w-0 truncate text-foreground">{edge.srcName}</span>
                    <ArrowRight className="size-3 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate text-foreground">{edge.dstName}</span>
                    <span className="text-xs text-muted-foreground">{edge.emails.toLocaleString()}</span>
                  </button>
                </li>
              ))}
            </ol>
          )}
        </Section>
      </div>

      {imageIds.length > 0 && (
        <Section title="A spread of the images">
          <div className="grid grid-cols-6 gap-2 sm:grid-cols-8 lg:grid-cols-12">
            {imageIds.map((imageId, index) => (
              <ImageThumb key={imageId} imageId={imageId} onOpen={() => setOpenImage(index)} />
            ))}
          </div>
        </Section>
      )}
      {openImage !== null && (
        <ImageViewerDialog
          imageId={imageIds[openImage]}
          isOpen
          onOpenChange={(open) => !open && setOpenImage(null)}
          onNext={() => setOpenImage(openImage + 1)}
          onPrev={() => setOpenImage(openImage - 1)}
          hasMore={openImage < imageIds.length - 1}
          hasPrev={openImage > 0}
        />
      )}
    </div>
  );
}
