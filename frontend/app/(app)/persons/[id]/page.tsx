"use client";

import { EntityDatasets } from "@/features/datasets/components/entity-datasets";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Pagination } from "@/components/pagination";
import { PREVIEW_PAGE_SIZE } from "@/hooks/use-client-page";
import { PageHeader } from "@/components/page-header";
import { PageLoading } from "@/components/page-loading";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { CommentSection } from "@/features/comments/components/comment-section";
import { AddConnectionDialog } from "@/features/entities/components/add-connection-dialog";
import { AttachSelectorDialog } from "@/features/entities/components/attach-selector-dialog";
import { EntityMergePanel } from "@/features/entities/components/entity-merge-list";
import { EntityNamesPanel } from "@/features/entities/components/entity-names-panel";
import { EntitySelectorProposals } from "@/features/entities/components/entity-selector-proposals";
import { EntitySelectors } from "@/features/entities/components/entity-selectors";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { PersonIdentityDocuments } from "@/features/identity-documents/components/person-identity-documents";
import { AttributeField } from "@/features/entities/components/entity-attribute-values";
import { entityAttributesKey, useEntityAttributes } from "@/features/entities/hooks/use-entity-attributes";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { BirthDateMatchNotice } from "@/features/persons/components/birth-date-match-notice";
import { Section } from "@/features/entities/components/section";
import { EntitySourcesSection, useEntitySourceTotal } from "@/features/entities/components/entity-sources";
import { useEntityProfile, useEntityRelatedPage, useEntitySelectorsPage } from "@/features/entities/hooks/use-entities";
import { FAMILY_ROLE_INVERSE } from "@/features/entities/types";
import { PersonEventsSection } from "@/features/events/components/person-events-section";
import { EntityLocationsSection } from "@/features/locations/components/entity-locations-section";
import { EAGER_FACE_COUNT, FaceCard } from "@/features/faces/components/face-card";
import { FaceSelectionBar } from "@/features/faces/components/face-selection-bar";
import { useUnassignFaces } from "@/features/faces/hooks/use-assign-face";
import { useGridSelection } from "@/hooks/use-grid-selection";
import { PERSON_FACES_PAGE_SIZE, usePersonFaces } from "@/features/faces/hooks/use-person-faces";
import { useRejectFaces } from "@/features/faces/hooks/use-reject-faces";
import { ImageViewerDialog } from "@/features/images/components/image-viewer-dialog";
import { FacePublic } from "@/features/faces/types";
import type { Person, PersonSourceType, PersonUpdate, SexType } from "@/features/persons/types";
import { EditPersonDialog } from "@/features/persons/components/edit-person-dialog";
import { MergePersonDialog } from "@/features/persons/components/merge-person-dialog";
import { PersonExamplesGallery } from "@/features/persons/components/person-examples-gallery";
import {
  useDeletePerson,
  usePerson,
  usePersonRepresentativeFaces,
  useUpdatePerson,
} from "@/features/persons/hooks/use-persons";
import { useQueryClient } from "@tanstack/react-query";
import {
  BadgeCheck,
  Ellipsis,
  FileText,
  Fingerprint,
  Loader2,
  type LucideIcon,
  Merge,
  Network,
  Pencil,
  Plus,
  ScanFace,
  Share2,
  Tags,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useMemo, useState } from "react";
import { humanize } from "@/lib/utils";

const SOURCE_LABELS: Record<PersonSourceType, string> = {
  manual: "Added manually",
  faceClustering: "From face clustering",
};

/** Connection chips wrap several to a line, so a page holds a few lines of them. */
const CONNECTIONS_PAGE_SIZE = 12;

/** Aliases shown before "+N more". */
const ALIAS_PREVIEW = 4;

/** A person's other names as chips: the first few, the rest behind "+N more". */
function AliasChips({ aliases }: { aliases: string[] }) {
  const chip = "h-6 border-border bg-muted/40 px-2 text-xs font-normal text-foreground";
  const rest = aliases.slice(ALIAS_PREVIEW);
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Also known as</span>
      {aliases.slice(0, ALIAS_PREVIEW).map((alias) => (
        <Badge key={alias} variant="outline" className={chip}>
          {alias}
        </Badge>
      ))}
      {rest.length > 0 && (
        <Popover>
          <PopoverTrigger className="h-6 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-muted/60 hover:text-foreground">
            +{rest.length} more
          </PopoverTrigger>
          <PopoverContent align="start" className="w-80">
            <div className="flex flex-wrap gap-1.5">
              {rest.map((alias) => (
                <Badge key={alias} variant="outline" className={chip}>
                  {alias}
                </Badge>
              ))}
            </div>
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
}

/** The person update that stores (or, for a stored nationality, removes) one value found in the data. */
function attributeUpdate(person: Person, attribute: string, value: string): PersonUpdate {
  if (attribute === "sex") return { sex: value as SexType };
  if (attribute === "place_of_birth") return { placeOfBirth: value };
  if (attribute === "nationality") {
    return {
      nationalities: person.nationalities.includes(value)
        ? person.nationalities.filter((code) => code !== value)
        : [...person.nationalities, value],
    };
  }
  return { dateOfBirth: value };
}

export default function PersonDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();

  const { data: person, isPending } = usePerson(id);
  const { data: representativeFaces, isPending: repPending } = usePersonRepresentativeFaces(id);
  const { data: profile } = useEntityProfile(id);
  const { data: attributes } = useEntityAttributes(id);
  const sourceTotal = useEntitySourceTotal(id);
  const [facePage, setFacePage] = useState(1);
  const { data: facesData, isPending: facesPending, isFetching: facesFetching } = usePersonFaces(id, facePage);

  const deletePerson = useDeletePerson(() => router.replace("/persons"));
  const updatePerson = useUpdatePerson(id);
  const queryClient = useQueryClient();

  const [isEditOpen, setIsEditOpen] = useState(false);
  const [isMergeOpen, setIsMergeOpen] = useState(false);
  const [mergeSourceId, setMergeSourceId] = useState<string | undefined>();
  const [isDeleteOpen, setIsDeleteOpen] = useState(false);
  const [isAddSelectorOpen, setIsAddSelectorOpen] = useState(false);
  const [isAddConnectionOpen, setIsAddConnectionOpen] = useState(false);
  const [selectedFace, setSelectedFace] = useState<FacePublic | null>(null);

  const recentFaces = useMemo(() => facesData?.data ?? [], [facesData]);
  const faceTotal = facesData?.total ?? 0;
  const selectedIndex = selectedFace ? recentFaces.findIndex((f) => f.id === selectedFace.id) : -1;

  const faceSelection = useGridSelection();
  const unassignFaces = useUnassignFaces(faceSelection.clear);
  const rejectFaces = useRejectFaces();
  const recentFaceIds = useMemo(() => recentFaces.map((f) => f.id), [recentFaces]);

  const [selectorPage, setSelectorPage] = useState(1);
  const { data: selectorsData, isFetching: selectorsFetching } = useEntitySelectorsPage(
    id,
    selectorPage,
    PREVIEW_PAGE_SIZE
  );
  const selectors = selectorsData?.data ?? [];
  const selectorTotal = selectorsData?.total ?? 0;
  const [connectionPage, setConnectionPage] = useState(1);
  const { data: connectionsData, isFetching: connectionsFetching } = useEntityRelatedPage(id, {
    page: connectionPage,
    limit: CONNECTIONS_PAGE_SIZE,
    excludeEntityType: "selector",
  });
  const related = connectionsData?.data ?? [];
  const connectionTotal = connectionsData?.total ?? 0;
  const fileCount = profile?.fileCount ?? 0;

  if (isPending || !person) {
    return <PageLoading icon={ScanFace} label="Loading person…" />;
  }

  const displayName = person.name || "Unnamed person";
  const textSearchHref =
    (profile?.mentionCounts.text ?? 0) + (profile?.mentionCounts.pattern ?? 0) > 0
      ? `/search/text?entityId=${id}`
      : null;

  const stats: {
    label: string;
    value: number;
    href?: string;
    Icon: LucideIcon;
  }[] = [
    {
      label: "Faces",
      value: faceTotal,
      href: "#faces",
      Icon: ScanFace,
    },
    {
      label: "Sources",
      value: sourceTotal ?? fileCount,
      href: "#sources",
      Icon: FileText,
    },
    {
      label: "Selectors",
      value: selectorTotal,
      href: "#selectors",
      Icon: Fingerprint,
    },
    {
      label: "Connections",
      value: connectionTotal,
      href: "#connections",
      Icon: Network,
    },
  ];

  return (
    <div className="relative mx-auto max-w-400 px-6 pb-24 pt-5">
      <PageHeader
        eyebrow="Person"
        value={
          fileCount
            ? `${faceTotal.toLocaleString()} faces · named in ${fileCount.toLocaleString()} file${fileCount === 1 ? "" : "s"}`
            : `${faceTotal.toLocaleString()} faces`
        }
        actions={
          <>
            <Button asChild variant="outline" className="h-9 gap-2 text-xs">
              <Link href="#sources">
                <FileText size={14} />
                Sources
              </Link>
            </Button>
            <Button variant="outline" onClick={() => setIsEditOpen(true)} className="h-9 gap-2 text-xs">
              <Pencil size={14} />
              Edit
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon" aria-label="More actions" className="h-9 w-9">
                  <Ellipsis size={14} />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-64">
                <DropdownMenuItem onSelect={() => setIsMergeOpen(true)} className="items-start">
                  <Merge size={14} className="mt-0.5" />
                  <div>
                    <div>Merge with another person</div>
                    <div className="text-[11px] text-muted-foreground">
                      Same person recorded twice — combine faces, names and links into one
                    </div>
                  </div>
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem variant="destructive" onSelect={() => setIsDeleteOpen(true)}>
                  <Trash2 size={14} />
                  Delete person
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />

      <div className="w-full max-w-5xl">
        {/* Identity header */}
        <div className="flex flex-col gap-4 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
          <div className="flex items-start gap-6">
            <PersonExamplesGallery personId={id} faces={representativeFaces ?? []} isPending={repPending} />

            <div className="flex min-w-0 flex-1 flex-col gap-3">
              <div>
                <h1 className="text-2xl font-bold leading-tight text-foreground [overflow-wrap:anywhere]">
                  {displayName}
                </h1>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  {person.isVerified && (
                    <Badge className="h-6 gap-1.5 border-none bg-primary/10 px-2.5 text-xs text-primary">
                      <BadgeCheck size={14} /> Verified
                    </Badge>
                  )}
                  <span>{SOURCE_LABELS[person.source]}</span>
                </div>
              </div>

              {person.aliases.length > 0 && <AliasChips aliases={person.aliases} />}

              <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-4">
                {(
                  [
                    ["Sex", "sex", person.sex ? [person.sex] : []],
                    ["Date of birth", "date_of_birth", person.dateOfBirth ? [person.dateOfBirth] : []],
                    ["Place of birth", "place_of_birth", person.placeOfBirth ? [person.placeOfBirth] : []],
                    ["Nationality", "nationality", person.nationalities],
                  ] as const
                ).map(([label, name, stored]) => (
                  <AttributeField
                    key={name}
                    label={label}
                    name={name}
                    stored={[...stored]}
                    attribute={attributes?.find((a) => a.attribute === name)}
                    isSaving={updatePerson.isPending}
                    onUse={(attribute, value) =>
                      updatePerson.mutate(attributeUpdate(person, attribute, value), {
                        onSuccess: () => {
                          queryClient.invalidateQueries({ queryKey: entityAttributesKey(id) });
                          queryClient.invalidateQueries({ queryKey: ["identity-documents"] });
                        },
                      })
                    }
                  />
                ))}
              </dl>

              {person.notes && <p className="text-sm leading-relaxed text-foreground">{person.notes}</p>}

              {profile && <EntityDatasets entityId={profile.entity.id} datasetIds={profile.entity.datasetIds} />}

              {person.tags.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {person.tags.map((tag) => (
                    <Badge
                      key={tag}
                      variant="outline"
                      className="h-7 border-border bg-muted/40 px-3 text-sm text-foreground"
                    >
                      #{tag}
                    </Badge>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Count strip */}
          <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-4">
            {stats.map((s) => {
              const body = (
                <>
                  <s.Icon size={18} className="shrink-0 text-primary/60 transition-colors group-hover:text-primary" />
                  <div className="min-w-0">
                    <div className="text-lg font-semibold text-foreground">{s.value}</div>
                    <div className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground transition-colors group-hover:text-primary">
                      {s.label}
                    </div>
                  </div>
                </>
              );
              return s.href ? (
                <a
                  key={s.label}
                  href={s.href}
                  className="group flex items-center gap-3 bg-card px-4 py-3 transition-colors hover:bg-primary/5"
                >
                  {body}
                </a>
              ) : (
                <div key={s.label} className="group flex items-center gap-3 bg-card px-4 py-3">
                  {body}
                </div>
              );
            })}
          </div>
        </div>

        {/* Stacked sections */}
        <div className="mt-8 flex flex-col gap-10">
          {profile && <EntityMergePanel entity={profile.entity} />}
          <BirthDateMatchNotice
            personId={id}
            onReview={(otherId) => {
              setMergeSourceId(otherId);
              setIsMergeOpen(true);
            }}
          />
          <EntitySelectorProposals entityId={id} entityName={displayName} />

          <Section
            id="selectors"
            title="Selectors"
            icon={<Fingerprint size={14} className="text-primary" />}
            action={
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setIsAddSelectorOpen(true)}
                className="h-7 gap-1.5 text-xs font-medium text-primary hover:text-primary"
              >
                <Plus size={13} />
                Add
              </Button>
            }
          >
            <EntitySelectors
              entityId={id}
              selectors={selectors}
              selectorMentions={selectorsData?.selectorMentions ?? []}
              showMentionPreviews={false}
            />
            <Pagination
              variant="compact"
              showRange
              currentPage={selectorPage}
              totalItems={selectorTotal}
              itemsPerPage={PREVIEW_PAGE_SIZE}
              onPageChange={setSelectorPage}
              isLoading={selectorsFetching}
              className="mt-2 pb-0"
            />
          </Section>

          <PersonIdentityDocuments personId={id} />
          <Section id="faces" title="Faces" icon={<ScanFace size={14} className="text-primary" />}>
            {facesPending ? (
              <Loader2 size={16} className="animate-spin text-muted-foreground" />
            ) : recentFaces.length ? (
              <>
                <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
                  {recentFaces.map((face, index) => (
                    <FaceCard
                      key={face.id}
                      face={face}
                      isEager={index < EAGER_FACE_COUNT}
                      onExpand={setSelectedFace}
                      onFindSimilar={(faceId) => router.push(`/faces?similar=${faceId}`)}
                      onReject={(f) => rejectFaces.mutate([f.id])}
                      isSelected={faceSelection.selectedIds.has(face.id)}
                      isSelectionActive={faceSelection.selectedIds.size > 0}
                      onToggleSelect={(f, range) => faceSelection.toggle(f.id, recentFaceIds, range)}
                    />
                  ))}
                </div>
                <FaceSelectionBar
                  selection={faceSelection}
                  loadedIds={recentFaceIds}
                  onUnassign={unassignFaces.mutate}
                  isUnassigning={unassignFaces.isPending}
                />
                <Pagination
                  variant="compact"
                  showRange
                  currentPage={facePage}
                  totalItems={faceTotal}
                  itemsPerPage={PERSON_FACES_PAGE_SIZE}
                  onPageChange={setFacePage}
                  isLoading={facesFetching}
                  className="mt-3 pb-0"
                />
              </>
            ) : (
              <p className="text-[11px] italic text-muted-foreground">No faces assigned to this person yet.</p>
            )}
          </Section>

          <PersonEventsSection entityId={id} />

          <EntityLocationsSection entityId={id} />

          <EntitySourcesSection entityId={id} from={`/persons/${id}`} textSearchHref={textSearchHref} />

          <Section
            id="connections"
            title="Connections"
            icon={<Network size={14} className="text-primary" />}
            action={
              <div className="flex items-center gap-1">
                {related.length > 0 && (
                  <>
                    <Button
                      asChild
                      variant="ghost"
                      size="sm"
                      className="h-7 gap-1.5 text-xs font-medium text-muted-foreground hover:text-primary"
                    >
                      <Link href={`/graph?seed=${id}`}>
                        <Share2 size={13} />
                        Open in graph
                      </Link>
                    </Button>
                  </>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setIsAddConnectionOpen(true)}
                  className="h-7 gap-1.5 text-xs font-medium text-primary hover:text-primary"
                >
                  <Plus size={13} />
                  Add
                </Button>
              </div>
            }
          >
            {related.length > 0 ? (
              <>
                <ul className="mb-4 flex flex-wrap gap-2">
                  {related.map((r, i) => {
                    const m = ENTITY_TYPE_META[r.entity.entityType];
                    const rawRole = typeof r.attributes?.role === "string" ? r.attributes.role : null;
                    // The stored role is "source is <role> of target"; on an
                    // incoming edge show the inverse so it reads from here.
                    const role = rawRole
                      ? r.direction === "in"
                        ? (FAMILY_ROLE_INVERSE[rawRole] ?? rawRole)
                        : rawRole
                      : null;
                    return (
                      <li key={`${r.entity.id}-${i}`}>
                        <Link
                          href={`/entities/${r.entity.id}`}
                          className="flex items-center gap-1.5 rounded-lg border border-border bg-muted/40 px-2.5 py-1.5 text-xs hover:border-primary/40"
                        >
                          <m.Icon size={12} className={m.textClass} />
                          <span className="font-medium text-foreground">{r.entity.displayName}</span>
                          <span className="text-[11px] uppercase text-muted-foreground">
                            {role ?? humanize(r.relationshipType)}
                          </span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
                <Pagination
                  variant="compact"
                  showRange
                  currentPage={connectionPage}
                  totalItems={connectionTotal}
                  itemsPerPage={CONNECTIONS_PAGE_SIZE}
                  onPageChange={setConnectionPage}
                  isLoading={connectionsFetching}
                  className="-mt-2 pb-0"
                />
              </>
            ) : (
              <p className="text-[11px] italic text-muted-foreground">
                No connections yet. Link this person to family, associates, or other entities.
              </p>
            )}
          </Section>

          {profile && (
            <Section id="names" title="Names in the evidence" icon={<Tags size={14} className="text-primary" />}>
              <EntityNamesPanel entity={profile.entity} />
            </Section>
          )}

          {/* CommentSection renders its own "Comments" header -- no Section
            wrapper, or the heading shows twice. */}
          <section id="comments" className="scroll-mt-20">
            <div className="rounded-2xl border border-border bg-muted/40 p-5 backdrop-blur-2xl">
              <CommentSection commentableType="entity" commentableId={id} />
            </div>
          </section>
        </div>
      </div>

      <EditPersonDialog person={person} isOpen={isEditOpen} onOpenChange={setIsEditOpen} />

      <ConfirmDialog
        open={isDeleteOpen}
        onOpenChange={setIsDeleteOpen}
        title="Delete this person?"
        description={
          <>
            This permanently deletes <strong className="text-foreground">{displayName}</strong> and their entry in the
            knowledge graph. Their {faceTotal.toLocaleString()} face
            {faceTotal === 1 ? "" : "s"} are unlinked, not deleted, and can be reassigned to someone else; mentions
            naming them become unresolved. Their {(profile?.relatedTotal ?? 0).toLocaleString()} relationship
            {(profile?.relatedTotal ?? 0) === 1 ? "" : "s"}, pending face/resolution matches, and comments are deleted
            outright. This can&apos;t be undone.
          </>
        }
        confirmLabel="Delete person"
        isPending={deletePerson.isPending}
        onConfirm={() => deletePerson.mutate(id)}
      />

      <MergePersonDialog
        person={person}
        isOpen={isMergeOpen}
        initialSourceId={mergeSourceId}
        onOpenChange={(open) => {
          setIsMergeOpen(open);
          if (!open) setMergeSourceId(undefined);
        }}
        onMerged={(keptId) => {
          if (keptId !== id) router.replace(`/persons/${keptId}`);
        }}
      />

      <AttachSelectorDialog
        entityId={id}
        entityLabel={displayName}
        isOpen={isAddSelectorOpen}
        onOpenChange={setIsAddSelectorOpen}
      />

      <AddConnectionDialog
        entityId={id}
        entityLabel={displayName}
        isOpen={isAddConnectionOpen}
        onOpenChange={setIsAddConnectionOpen}
      />

      {selectedFace && selectedIndex >= 0 && (
        <ImageViewerDialog
          imageId={recentFaces[selectedIndex].imageId}
          focusFaceId={recentFaces[selectedIndex].id}
          isOpen={!!selectedFace}
          onOpenChange={(open) => !open && setSelectedFace(null)}
          onNext={() => setSelectedFace(recentFaces[Math.min(selectedIndex + 1, recentFaces.length - 1)])}
          onPrev={() => setSelectedFace(recentFaces[Math.max(selectedIndex - 1, 0)])}
          hasMore={selectedIndex < recentFaces.length - 1}
          hasPrev={selectedIndex > 0}
          onFindSimilarFace={(faceId) => router.push(`/faces?similar=${faceId}`)}
        />
      )}
    </div>
  );
}
