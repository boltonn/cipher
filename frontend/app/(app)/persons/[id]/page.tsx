"use client";

import { EntityDatasets } from "@/features/datasets/components/entity-datasets";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Pagination } from "@/components/pagination";
import { PREVIEW_PAGE_SIZE } from "@/hooks/use-client-page";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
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
import { EntityCounts, mentionTotal } from "@/features/entities/components/entity-counts";
import { entityAttributesKey, useEntityAttributes } from "@/features/entities/hooks/use-entity-attributes";
import { BirthDateMatchNotice } from "@/features/persons/components/birth-date-match-notice";
import { RestrictedEvidenceNote } from "@/features/entities/components/restricted-evidence";
import { Section } from "@/features/entities/components/section";
import { EntitySourcesSection } from "@/features/entities/components/entity-sources";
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
import type { Person, PersonUpdate, SexType } from "@/features/persons/types";
import { PersonSourceLabel } from "@/features/persons/components/person-source-label";
import { EditPersonDialog } from "@/features/persons/components/edit-person-dialog";
import { MergePersonDialog } from "@/features/persons/components/merge-person-dialog";
import { PersonExamplesGallery } from "@/features/persons/components/person-examples-gallery";
import { PersonPicker } from "@/features/persons/components/person-picker";
import {
  useDeletePerson,
  usePerson,
  usePersonRepresentativeFaces,
  usePersonSuggestedRepresentatives,
  useUpdatePerson,
} from "@/features/persons/hooks/use-persons";
import { useQueryClient } from "@tanstack/react-query";
import {
  BadgeCheck,
  Ellipsis,
  Fingerprint,
  Merge,
  Network,
  Pencil,
  Plus,
  ScanFace,
  Search,
  Share2,
  Tags,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useMemo, useState } from "react";
import { humanize } from "@/lib/utils";
import { EntityTags } from "@/features/tags/components/entity-tags";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { AliasChips } from "@/features/entities/components/alias-chips";

/** Connection chips wrap several to a line, so a page holds a few lines of them. */
const CONNECTIONS_PAGE_SIZE = 12;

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
  const { data: suggestedRepresentatives } = usePersonSuggestedRepresentatives(id);
  const { data: profile } = useEntityProfile(id);
  const { data: attributes } = useEntityAttributes(id);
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

  if (isPending || !person) {
    return <PersonPageSkeleton />;
  }

  const displayName = entityLabel(person.name);
  const textSearchHref =
    (profile?.mentionCounts.text ?? 0) + (profile?.mentionCounts.pattern ?? 0) > 0
      ? `/search/text?entityId=${id}`
      : null;

  return (
    <div className="relative mx-auto max-w-400 px-6 pb-24 pt-5">
      <PageHeader
        eyebrow="Person"
        actions={
          <>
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

      <div className="w-full">
        {/* Identity header */}
        <div className="rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
          <div className="flex min-w-0 items-start gap-6">
            <PersonExamplesGallery
              personId={id}
              faces={representativeFaces ?? []}
              suggestions={suggestedRepresentatives}
              isPending={repPending}
            />

            <div className="flex min-w-0 flex-1 flex-col gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <h1 className="text-2xl font-bold leading-tight text-foreground [overflow-wrap:anywhere]">
                    {displayName}
                  </h1>
                  {!person.name && (
                    <PersonPicker
                      withAvatars
                      allowCreate={false}
                      excludeId={id}
                      align="start"
                      onSelect={(otherId) => {
                        setMergeSourceId(otherId);
                        setIsMergeOpen(true);
                      }}
                      onUseName={(name) => updatePerson.mutate({ name })}
                    >
                      <Button variant="outline" size="sm" className="h-8 gap-1.5 text-xs">
                        <Search size={13} />
                        Name this person
                      </Button>
                    </PersonPicker>
                  )}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  {person.isVerified && (
                    <Badge className="h-6 gap-1.5 border-none bg-primary/10 px-2.5 text-xs text-primary">
                      <BadgeCheck size={14} /> Verified
                    </Badge>
                  )}
                  <PersonSourceLabel person={person} className="text-xs" />
                </div>
                <EntityCounts
                  className="mt-3"
                  counts={[
                    { label: "faces", one: "face", value: facesData?.total, href: "#faces" },
                    {
                      label: "mentions",
                      one: "mention",
                      value: mentionTotal(profile?.mentionCounts),
                      href: "#sources",
                    },
                    { label: "selectors", one: "selector", value: selectorsData?.total, href: "#selectors" },
                    { label: "connections", one: "connection", value: connectionsData?.total, href: "#connections" },
                  ]}
                />
              </div>

              {person.aliases.length > 0 && <AliasChips aliases={person.aliases} />}

              <dl className="flex flex-wrap gap-x-10 gap-y-3 py-1">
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

              <EntityTags entityId={person.id} tags={person.tags} isPerson />
            </div>
          </div>
        </div>

        <div className="mt-8 grid gap-10 xl:grid-cols-[minmax(0,1fr)_26rem]">
          <div className="flex min-w-0 flex-col gap-10">
            {profile && <EntityMergePanel entity={profile.entity} />}
            <BirthDateMatchNotice
              personId={id}
              onReview={(otherId) => {
                setMergeSourceId(otherId);
                setIsMergeOpen(true);
              }}
            />
            <EntitySelectorProposals entityId={id} entityName={displayName} />

            <PersonIdentityDocuments personId={id} />
            <Section
              id="faces"
              title="Faces"
              icon={<ScanFace size={14} className="text-primary" />}
              emptyText={!facesPending && faceTotal === 0 ? "None assigned yet" : undefined}
            >
              {facesPending ? (
                <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
                  {Array.from({ length: 6 }, (_, i) => (
                    <Skeleton key={i} className="aspect-square rounded-xl" />
                  ))}
                </div>
              ) : recentFaces.length ? (
                <>
                  <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
                    {recentFaces.map((face, index) => (
                      <FaceCard
                        key={face.id}
                        face={face}
                        isEager={index < EAGER_FACE_COUNT}
                        showPersonName={false}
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
              ) : null}
              <RestrictedEvidenceNote entityId={id} kind="face" className="mt-2" />
            </Section>

            <PersonEventsSection entityId={id} />

            <EntityLocationsSection entityId={id} />

            <EntitySourcesSection entityId={id} from={`/persons/${id}`} textSearchHref={textSearchHref} />

            {profile && (
              <Section id="names" title="Names in the evidence" icon={<Tags size={14} className="text-primary" />}>
                <EntityNamesPanel entity={profile.entity} />
              </Section>
            )}
          </div>

          {/* Side column: compact lists that stay short however much evidence there is. */}
          <aside className="flex min-w-0 flex-col gap-10">
            <Section
              id="selectors"
              title="Selectors"
              icon={<Fingerprint size={14} className="text-primary" />}
              emptyText={selectorsData && selectorTotal === 0 ? "None yet" : undefined}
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
              {selectorTotal > 0 && (
                <>
                  <EntitySelectors
                    entityId={id}
                    selectors={selectors}
                    selectorMentions={selectorsData?.selectorMentions ?? []}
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
                </>
              )}
            </Section>

            <Section
              id="connections"
              title="Connections"
              icon={<Network size={14} className="text-primary" />}
              emptyText={connectionsData && connectionTotal === 0 ? "None yet" : undefined}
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
                            <span className="font-medium text-foreground">{entityLabel(r.entity.displayName)}</span>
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
              ) : null}
              <RestrictedEvidenceNote entityId={id} kind="relationship" className="mt-2" />
            </Section>

            {/* CommentSection renders its own "Comments" header -- no Section
              wrapper, or the heading shows twice. */}
            <section id="comments" className="scroll-mt-20">
              <div className="rounded-2xl border border-border bg-muted/40 p-5 backdrop-blur-2xl">
                <CommentSection commentableType="entity" commentableId={id} />
              </div>
            </section>
          </aside>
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

/** The page's own shape while the person loads: identity card with its counts, then the faces grid. */
function PersonPageSkeleton() {
  return (
    <div className="mx-auto max-w-400 px-6 pb-24 pt-5" aria-busy="true" aria-label="Loading person">
      <Skeleton className="mb-6 h-9 w-40" />
      <div className="flex items-start gap-6 rounded-2xl border border-border bg-muted/40 p-6">
        <Skeleton className="h-50 w-42 rounded-xl" />
        <div className="flex flex-1 flex-col gap-3">
          <Skeleton className="h-7 w-64" />
          <Skeleton className="h-5 w-20" />
          <Skeleton className="h-4 w-96" />
          <div className="flex flex-wrap gap-x-10 gap-y-3 py-1">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-9 w-28" />
            ))}
          </div>
        </div>
      </div>
      <div className="mt-8 grid grid-cols-3 gap-3 sm:grid-cols-6 xl:mr-[calc(26rem+2.5rem)]">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="aspect-square rounded-xl" />
        ))}
      </div>
    </div>
  );
}
