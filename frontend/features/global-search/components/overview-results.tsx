"use client";

import { facesService } from "@/features/faces/api";
import type { FacePublic } from "@/features/faces/types";
import { toGroupedFileResult } from "@/features/search/api";
import { FileResultGroup } from "@/features/search/components/file-result-group";
import { cn } from "@/lib/utils";
import { format, parseISO } from "date-fns";
import { CalendarDays, FileText, Image as ImageIcon, MapPin, Paperclip, Smile, Waypoints } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useState } from "react";
import { ImageViewerDialog } from "@/features/images/components/image-viewer-dialog";
import type { LanePage } from "../hooks/use-search-actions";
import type { LaneName, OverviewFilters, OverviewResponse } from "../types";
import { EntityRow, TopMatch } from "./entity-match";
import { ExpandableLane } from "./expandable-lane";
import { LaneSection } from "./lane-section";
import { ImageThumb } from "./image-thumb";
import { TimeHistogram } from "./time-histogram";

interface OverviewResultsProps {
  overview: OverviewResponse;
  /** The AI read the search as about what's in photos: images lead unless the query named someone. */
  isVisual?: boolean;
  onAddFilters: (filters: Partial<OverviewFilters>) => void;
  /** Open a lane's own page with this search. */
  onSeeAll: (lane: LanePage, options?: { personIds?: string[] }) => void;
}

const FACES_SHOWN = 8;

const rowClass =
  "flex items-center gap-3 rounded-lg px-2 py-1.5 text-sm text-foreground transition-colors hover:bg-muted";

/** The people whose faces the search found. */
export function facePersonIds(overview: OverviewResponse) {
  return [...new Set(overview.faces.items.flatMap((face) => face.personId ?? face.candidatePersonId ?? []))];
}

/** A face crop linking to its person (assigned, else the suggested match), or to similar faces. */
function FaceTile({ face }: { face: FacePublic }) {
  const personId = face.personId ?? face.candidatePersonId;
  const name = face.personName ?? face.candidatePersonName;
  return (
    <Link
      href={personId ? `/persons/${personId}` : `/faces?similar=${face.id}`}
      className="group block min-w-0"
      title={face.personName ? face.personName : name ? `Possible match: ${name}` : "Find similar faces"}
    >
      <span className="block aspect-square overflow-hidden rounded-md border border-border bg-muted">
        {/* eslint-disable-next-line @next/next/no-img-element -- API-served thumbnails, not static assets */}
        <img
          src={facesService.getFaceThumbnailUrl(face.id)}
          alt={name ?? ""}
          loading="lazy"
          className="size-full object-cover transition-transform group-hover:scale-105"
        />
      </span>
      <span
        className={cn("mt-1 block truncate text-xs", face.personName ? "text-muted-foreground" : "text-annotation")}
      >
        {face.personName ?? (name ? `${name}?` : "Unassigned")}
      </span>
    </Link>
  );
}

/**
 * The results page body. Main column: the featured lane, then text. Side column: everything else in the
 * layout's order, under the main one on narrow screens.
 */
export function OverviewResults({ overview, isVisual, onAddFilters, onSeeAll }: OverviewResultsProps) {
  const router = useRouter();
  const { layout, request } = overview;
  const query = request.query;
  const images = overview.images.items;
  const [openImage, setOpenImage] = useState<number | null>(null);

  const promoteImages =
    isVisual && images.length > 0 && (layout.queryKind === "topic" || layout.queryKind === "question");
  const hero = promoteImages ? "images" : layout.hero;
  const topMatch = hero === "entities" ? overview.entities.items[0] : undefined;
  const otherEntities = topMatch ? overview.entities.items.slice(1) : overview.entities.items;

  const lanes: Record<LaneName, (isMain: boolean) => React.ReactNode> = {
    entities: () => (
      <LaneSection
        key="entities"
        title={topMatch ? "Other name matches" : "Entities"}
        icon={<Waypoints className="size-4" />}
        lane={overview.entities}
        countLabel=""
        onSeeAll={() => onSeeAll("entities")}
      >
        <div className="-mx-2 space-y-0.5">
          {otherEntities.map((entity) => (
            <EntityRow key={entity.id} entity={entity} onFilter={() => onAddFilters({ entityIds: [entity.id] })} />
          ))}
        </div>
      </LaneSection>
    ),
    text: () => (
      <LaneSection
        key="text"
        title="Text"
        icon={<FileText className="size-4" />}
        lane={overview.text}
        onSeeAll={() => onSeeAll("text")}
      >
        {overview.text.shape && overview.text.shape.dateHistogram.length > 1 && (
          <div className="mb-3">
            <p className="text-xs text-muted-foreground">
              When the top {overview.text.shape.sampleSize.toLocaleString()} matches were sent or written. Click a bar
              to narrow to it.
            </p>
            <TimeHistogram
              months={overview.text.shape.dateHistogram}
              height={64}
              onSelect={(bin) => onAddFilters({ dateFrom: bin.dateFrom, dateTo: bin.dateTo })}
            />
          </div>
        )}
        <div className="-mx-4 -mb-4 overflow-hidden rounded-b-xl border-t border-border">
          {overview.text.items.map((raw) => {
            const group = toGroupedFileResult(raw);
            return (
              <FileResultGroup
                key={group.fileId}
                group={group}
                isSelected={false}
                searchMode="hybrid"
                query={query || null}
                onSelect={() => router.push(`/files/${group.fileId}`)}
              />
            );
          })}
        </div>
      </LaneSection>
    ),
    faces: (isMain) => {
      const personIds = facePersonIds(overview);
      return (
        <LaneSection
          key="faces"
          title="Faces"
          icon={<Smile className="size-4" />}
          lane={overview.faces}
          onSeeAll={personIds.length ? () => onSeeAll("faces", { personIds }) : undefined}
        >
          <div className={cn("grid gap-2", isMain ? "grid-cols-4 sm:grid-cols-8" : "grid-cols-4")}>
            {overview.faces.items.slice(0, FACES_SHOWN).map((face) => (
              <FaceTile key={face.id} face={face} />
            ))}
          </div>
        </LaneSection>
      );
    },
    images: (isMain) => (
      <LaneSection
        key="images"
        title={`Images that look like “${layout.imageQuery ?? query}”`}
        icon={<ImageIcon className="size-4" />}
        lane={overview.images}
        onSeeAll={() => onSeeAll("images")}
      >
        <div className={cn("grid gap-2", isMain ? "grid-cols-4 sm:grid-cols-8" : "grid-cols-4")}>
          {images.map((image, index) => (
            <ImageThumb key={image.id} imageId={image.id} onOpen={() => setOpenImage(index)} />
          ))}
        </div>
      </LaneSection>
    ),
    files: () => (
      <ExpandableLane
        key="files"
        searchId={overview.searchId}
        name="files"
        title="File names"
        icon={<Paperclip className="size-4" />}
        lane={overview.files}
        renderItem={(file) => (
          <Link key={file.id} href={`/files/${file.id}`} className={rowClass}>
            <span className="min-w-0 flex-1 truncate">{file.filename}</span>
            <span className="text-xs text-muted-foreground">{file.filetypeGroup}</span>
          </Link>
        )}
      />
    ),
    events: () => (
      <LaneSection
        key="events"
        title="Events"
        icon={<CalendarDays className="size-4" />}
        lane={overview.events}
        onSeeAll={() => onSeeAll("events")}
      >
        <div className="space-y-0.5">
          {overview.events.items.map((event) => (
            <Link key={event.id} href={`/events?eventId=${event.id}`} className={rowClass}>
              <span className="min-w-0 flex-1 truncate text-left">{event.title}</span>
              <span className="text-xs text-muted-foreground">{format(parseISO(event.dateStart), "d MMM yyyy")}</span>
            </Link>
          ))}
        </div>
      </LaneSection>
    ),
    places: () => (
      <ExpandableLane
        key="places"
        searchId={overview.searchId}
        name="places"
        title="Places"
        icon={<MapPin className="size-4" />}
        lane={overview.places}
        renderItem={(place) => (
          <Link key={place.id} href={`/locations?locationId=${place.id}`} className={rowClass}>
            <span className="min-w-0 flex-1 truncate">{place.name}</span>
            <span className="text-xs text-muted-foreground">
              {[place.city, place.adminArea, place.country].filter(Boolean).join(", ")}
            </span>
          </Link>
        )}
      />
    ),
  };

  const isShown = (lane: LaneName) => layout.laneOrder.includes(lane);
  const main = (hero === "images" ? ["images", "text"] : topMatch ? ["faces", "text"] : ["text"]) as LaneName[];
  const side = layout.laneOrder.filter(
    (lane) => !main.includes(lane) && !(lane === "entities" && topMatch && otherEntities.length === 0)
  );
  const mainLanes = main.filter(isShown).map((lane) => <Fragment key={lane}>{lanes[lane](true)}</Fragment>);
  const sideLanes = side.map((lane) => <Fragment key={lane}>{lanes[lane](false)}</Fragment>);
  const hasMain = mainLanes.length > 0 || !!topMatch;
  return (
    <div className={cn("grid items-start gap-4", hasMain && side.length > 0 && "xl:grid-cols-[minmax(0,1fr)_22rem]")}>
      {hasMain && (
        <div className="min-w-0 space-y-4">
          {topMatch && <TopMatch entity={topMatch} onFilter={() => onAddFilters({ entityIds: [topMatch.id] })} />}
          {mainLanes}
        </div>
      )}
      {side.length > 0 && <div className="min-w-0 space-y-4">{sideLanes}</div>}
      {openImage !== null && (
        <ImageViewerDialog
          imageId={images[openImage].id}
          isOpen
          onOpenChange={(open) => !open && setOpenImage(null)}
          onNext={() => setOpenImage(openImage + 1)}
          onPrev={() => setOpenImage(openImage - 1)}
          hasMore={openImage < images.length - 1}
          hasPrev={openImage > 0}
        />
      )}
    </div>
  );
}
