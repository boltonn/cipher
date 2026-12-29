"use client";

import { HAS_OFFLINE_MAP } from "@/features/locations/lib/offline-map";
import { PageHeader } from "@/components/page-header";
import { PageError, PageLoading } from "@/components/page-loading";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CommentSection } from "@/features/comments/components/comment-section";
import { EntityDatasets } from "@/features/datasets/components/entity-datasets";
import { ChangeTypeButton } from "@/features/entities/components/change-type-menu";
import { EditEntityDialog } from "@/features/entities/components/edit-entity-dialog";
import { EntityGraph } from "@/features/entities/components/entity-graph";
import { EntityMergePanel } from "@/features/entities/components/entity-merge-list";
import { EntityRelationships, RelationshipSuggestions } from "@/features/entities/components/entity-relationships";
import { EntityCounts, mentionTotal } from "@/features/entities/components/entity-counts";
import { EntityNamesPanel } from "@/features/entities/components/entity-names-panel";
import { EntitySelectorProposals } from "@/features/entities/components/entity-selector-proposals";
import { EntitySourcesSection, useEntitySourceTotal } from "@/features/entities/components/entity-sources";
import { EntitySelectorsPanel } from "@/features/entities/components/entity-selectors-panel";
import { EntityTypeBadge } from "@/features/entities/components/entity-type-badge";
import { GroupMembers } from "@/features/entities/components/group-members";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { SamePhone } from "@/features/entities/components/same-phone";
import { Section } from "@/features/entities/components/section";
import { EventDossier } from "@/features/events/components/event-dossier";
import { EntityFaces } from "@/features/faces/components/entity-faces";
import { EntityEmblems } from "@/features/emblems/components/entity-emblems";
import { EntityAvatar } from "@/features/entities/components/entity-avatar";
import { PersonIdentityDocuments } from "@/features/identity-documents/components/person-identity-documents";
import { InvalidateEntityDialog } from "@/features/entities/components/invalidate-entity-dialog";
import { useEntityProfile, useEntityRelatedPage } from "@/features/entities/hooks/use-entities";
import type { EntityDetail } from "@/features/entities/types";
import { humanize } from "@/lib/utils";
import { Ban, BadgeCheck, Fingerprint, Network, Pencil, Tags, UsersRound, Waypoints } from "lucide-react";
import { apiErrorCode } from "@/lib/api-errors";
import Link from "next/link";
import { notFound, redirect, RedirectType, useRouter, useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { useCountryName } from "@/features/locations/components/country-select";
import { EntityTags } from "@/features/tags/components/entity-tags";
import { entityLabel } from "@/features/entities/lib/entity-label";
import { soleDatasetId } from "@/features/search/links";

export default function EntityDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const search = useSearchParams();
  const { data: profile, isPending, isError, error, refetch } = useEntityProfile(id);
  const sourceTotal = useEntitySourceTotal(id);
  // Selectors have a section of their own, so Relationships leaves them out -- except on a selector's own page.
  const excludeSelectors = profile !== undefined && profile.entity.entityType !== "selector";
  const { data: relationshipsPage } = useEntityRelatedPage(id, {
    page: 1,
    limit: 1,
    excludeEntityType: excludeSelectors ? "selector" : undefined,
  });
  const [isEditOpen, setEditOpen] = useState(false);
  const [isInvalidateOpen, setInvalidateOpen] = useState(false);

  if (apiErrorCode(error) === "notFound") notFound();
  if (isError) {
    return (
      <PageError
        className="mt-24"
        title="Couldn’t load this entity"
        body="Its profile didn’t come back. This is usually temporary — try again, or head back to the entity list."
        onRetry={() => refetch()}
      />
    );
  }

  if (isPending || !profile) {
    return <PageLoading icon={Network} label="Loading entity…" onRetry={() => refetch()} />;
  }

  const { entity, detail, fileCount, mentionCounts, selectorTotal } = profile;
  // People and organizations have richer pages of their own; this dossier is
  // for every other entity type.
  const ownPage =
    entity.entityType === "person" && !entity.isProvisional
      ? `/persons/${entity.id}`
      : entity.entityType === "organization"
        ? `/organizations/${id}`
        : null;
  if (ownPage) {
    const query = search.toString();
    redirect(query ? `${ownPage}?${query}` : ownPage, RedirectType.replace);
  }
  // An event added to the graph: its own dossier (participants, graph); the event is edited in its panel.
  if (entity.entityType === "event") return <EventDossier eventId={id} />;
  const meta = ENTITY_TYPE_META[entity.entityType];
  const isSelector = entity.entityType === "selector";
  const isEmblemOwner = entity.entityType === "group" && detail?.kind === "club";
  const textSearchHref =
    (mentionCounts.text ?? 0) + (mentionCounts.pattern ?? 0) > 0
      ? `/search/text?entityId=${id}${soleDatasetId(entity.datasetIds) ? `&datasetId=${soleDatasetId(entity.datasetIds)}` : ""}`
      : null;

  return (
    <div className="relative mx-auto max-w-400 px-6 pb-24 pt-5">
      <PageHeader
        eyebrow="Entity"
        value={`named in ${(sourceTotal ?? fileCount).toLocaleString()} file${(sourceTotal ?? fileCount) === 1 ? "" : "s"}`}
      />

      <div className="w-full max-w-5xl">
        {/* identity header */}
        <div className="flex flex-col gap-4 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-start gap-4">
              <span
                className={`flex h-12 w-12 items-center justify-center rounded-xl ${meta.bgClass} ${meta.textClass}`}
              >
                {isEmblemOwner ? (
                  <EntityAvatar
                    entityId={id}
                    entityType={entity.entityType}
                    fallback={<meta.Icon size={22} />}
                    className="h-10 w-10"
                  />
                ) : (
                  <meta.Icon size={22} />
                )}
              </span>
              <div>
                <div className="flex items-center gap-2.5">
                  <h1 className="text-xl font-bold text-foreground">{entityLabel(entity.displayName)}</h1>
                  {entity.isVerified && (
                    <Badge className="h-6 gap-1.5 border-none bg-primary/10 px-2.5 text-xs text-primary">
                      <BadgeCheck size={14} /> Verified
                    </Badge>
                  )}
                </div>
                <div className="mt-2 flex items-center gap-3">
                  <EntityTypeBadge
                    type={entity.entityType}
                    detail={(detail?.selectorType as string) ?? null}
                    subtype={(detail?.selectorSubtype as string) ?? null}
                  />
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setEditOpen(true)}
                className="h-9 gap-2 border-border/50 bg-muted/40 text-xs font-medium text-muted-foreground hover:text-primary"
              >
                <Pencil size={14} /> Edit
              </Button>
              <ChangeTypeButton
                entity={entity}
                onDone={(entityId) => entityId !== id && router.replace(`/entities/${entityId}`)}
              />
              {(entity.entityType !== "person" || entity.isProvisional) && (
                <>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setInvalidateOpen(true)}
                    className="h-9 gap-2 text-xs font-medium text-muted-foreground/70 hover:bg-destructive/10 hover:text-destructive"
                  >
                    <Ban size={14} /> Mark invalid
                  </Button>
                  <InvalidateEntityDialog
                    entity={entity}
                    open={isInvalidateOpen}
                    onOpenChange={setInvalidateOpen}
                    onDone={() => router.push("/entities")}
                  />
                </>
              )}
            </div>
          </div>

          <EntityCounts
            counts={[
              { label: "mentions", one: "mention", value: mentionTotal(mentionCounts), href: "#sources" },
              { label: "relationships", one: "relationship", value: relationshipsPage?.total, href: "#relationships" },
              ...(isSelector
                ? []
                : [{ label: "selectors", one: "selector", value: selectorTotal, href: "#selectors" }]),
            ]}
          />
          {entity.notes && <p className="text-sm leading-relaxed text-foreground">{entity.notes}</p>}

          <EntityTags entityId={entity.id} tags={entity.tags} />

          <EntityDatasets entityId={id} datasetIds={entity.datasetIds} />

          <DetailPanel entityType={entity.entityType} detail={detail} />
        </div>

        <div className="mt-8 flex flex-col gap-10">
          <EntityMergePanel entity={entity} />
          {!isSelector && <EntitySelectorProposals entityId={id} entityName={entityLabel(entity.displayName)} />}

          {isSelector && entity.selectorType === "phone" && <SamePhone entityId={id} />}

          {entity.entityType === "person" && <EntityFaces personId={id} />}

          {entity.entityType === "person" && <PersonIdentityDocuments personId={id} />}

          {isEmblemOwner && <EntityEmblems entityId={id} />}

          {entity.entityType === "group" && (
            <Section id="members" title="Members" icon={<UsersRound size={14} className="text-primary" />}>
              <GroupMembers entityId={id} />
            </Section>
          )}

          {!isSelector && (
            <Section id="names" title="Names in the evidence" icon={<Tags size={14} className="text-primary" />}>
              <EntityNamesPanel entity={entity} />
            </Section>
          )}

          <EntitySourcesSection entityId={id} from={`/entities/${id}`} textSearchHref={textSearchHref} />

          <Section
            id="relationships"
            title="Relationships"
            icon={<Waypoints size={14} className="text-primary" />}
            action={
              <Button
                asChild
                variant="ghost"
                size="sm"
                className="h-7 gap-1.5 text-xs font-medium text-primary hover:text-primary"
              >
                <Link href={`/graph?seed=${id}`}>
                  <Network size={13} /> Full graph
                </Link>
              </Button>
            }
          >
            <div className="space-y-4">
              <RelationshipSuggestions entityId={id} />
              <EntityRelationships entityId={id} excludeSelectors={excludeSelectors} />
              {(relationshipsPage?.total ?? 0) > 0 && <EntityGraph focusEntityId={id} depth={1} compact />}
            </div>
          </Section>

          {!isSelector && (
            <Section id="selectors" title="Selectors" icon={<Fingerprint size={14} className="text-primary" />}>
              <EntitySelectorsPanel entityId={id} />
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

      <EditEntityDialog entity={entity} detail={detail} isOpen={isEditOpen} onOpenChange={setEditOpen} />
    </div>
  );
}

function DetailRow({ label, value }: { label: string; value?: React.ReactNode }) {
  if (value == null || value === "") return null;
  return (
    <div className="flex justify-between gap-4 py-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right font-medium text-foreground">{value}</span>
    </div>
  );
}

function DetailPanel({ entityType, detail }: { entityType: string; detail?: EntityDetail | null }) {
  const g = (key: string) => detail?.[key] as string | number | undefined;
  const countryName = useCountryName();

  if (entityType === "location") {
    const lat = g("latitude");
    const lon = g("longitude");
    return (
      <div className="rounded-lg border border-border/60 bg-background/40 p-3">
        <DetailRow label="Address" value={g("address") as string} />
        <DetailRow label="City" value={g("city") as string} />
        <DetailRow label="Country" value={countryName(detail?.country as string | undefined)} />
        <DetailRow label="Admin area" value={g("adminArea") as string} />
        {lat != null && lon != null && (
          <DetailRow
            label="Coordinates"
            value={
              HAS_OFFLINE_MAP ? (
                `${Number(lat).toFixed(4)}, ${Number(lon).toFixed(4)}`
              ) : (
                <a
                  href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=12/${lat}/${lon}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary hover:underline"
                >
                  {Number(lat).toFixed(4)}, {Number(lon).toFixed(4)}
                </a>
              )
            }
          />
        )}
      </div>
    );
  }
  if (entityType === "group") {
    return (
      <div className="rounded-lg border border-border/60 bg-background/40 p-3">
        <DetailRow label="Kind" value={humanize((g("kind") as string | undefined) ?? "")} />
        <DetailRow label="Platform" value={humanize((g("platform") as string | undefined) ?? "")} />
        <DetailRow label="Identifier" value={g("key") as string} />
        <DetailRow label="Description" value={g("description") as string} />
      </div>
    );
  }
  if (entityType === "vehicle") {
    return (
      <div className="rounded-lg border border-border/60 bg-background/40 p-3">
        <DetailRow label="Make" value={g("make") as string} />
        <DetailRow label="Model" value={g("model") as string} />
        <DetailRow label="Year" value={g("year") != null ? String(g("year")) : ""} />
        <DetailRow label="Colour" value={g("color") as string} />
        <DetailRow label="Body type" value={humanize((g("bodyType") as string | undefined) ?? "")} />
        <DetailRow label="VIN" value={g("vin") as string} />
      </div>
    );
  }
  if (entityType === "selector") {
    return (
      <div className="rounded-lg border border-border/60 bg-background/40 p-3">
        <DetailRow label="Kind" value={humanize((g("selectorType") as string | undefined) ?? "")} />
        <DetailRow label="Normalized" value={g("normalizedValue") as string} />
        <DetailRow label="Raw" value={g("rawValue") as string} />
        <DetailRow label="Region" value={g("regionHint") as string} />
      </div>
    );
  }
  return null;
}
