"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { PageHeader } from "@/components/page-header";
import { PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { EntityGraph } from "@/features/entities/components/entity-graph";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { Section } from "@/features/entities/components/section";
import { CommentSection } from "@/features/comments/components/comment-section";
import { useEvent, useEventInGraph } from "@/features/events/api";
import { EventDetailSheet, ParticipantRow, TypeBadge } from "@/features/events/components/event-detail-sheet";
import { formatDateRange, formatEventStart } from "@/features/events/lib/format";
import { CalendarDays, Network, PanelRight, Unlink, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

/**
 * The page of an event an analyst added to the graph (an `event` entity sharing the event's id):
 * who took part, the graph around it, and comments. The event itself is edited in its panel.
 */
export function EventDossier({ eventId }: { eventId: string }) {
  const router = useRouter();
  const { data: event, isPending } = useEvent(eventId);
  const inGraph = useEventInGraph(eventId);
  const [isEventOpen, setEventOpen] = useState(false);
  const meta = ENTITY_TYPE_META.event;

  if (isPending || !event) return <PageLoading icon={CalendarDays} label="Loading event…" />;

  const participants = event.participants.filter((p) => !p.isResource);
  const dateRange = formatDateRange(event);

  return (
    <div className="relative mx-auto max-w-400 px-6 pb-24 pt-5">
      <PageHeader eyebrow="Event in the graph" value={`${participants.length} participants`} />

      <div className="w-full max-w-5xl">
        <div className="flex flex-col gap-4 rounded-2xl border border-border bg-muted/40 p-6 backdrop-blur-2xl">
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-start gap-4">
              <span
                className={`flex h-12 w-12 items-center justify-center rounded-xl ${meta.bgClass} ${meta.textClass}`}
              >
                <meta.Icon size={22} />
              </span>
              <div className="space-y-2">
                <h1 className="text-xl font-bold text-foreground">{event.title}</h1>
                <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                  <TypeBadge eventType={event.eventType} category={event.category} />
                  <span>
                    {formatEventStart(event)}
                    {dateRange && ` · ${dateRange}`}
                  </span>
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" className="h-9 gap-2 text-xs" onClick={() => setEventOpen(true)}>
                <PanelRight size={14} /> Open event
              </Button>
              <ConfirmDialog
                trigger={
                  <Button variant="ghost" size="sm" className="h-9 gap-2 text-xs text-muted-foreground">
                    <Unlink size={14} /> Remove from graph
                  </Button>
                }
                title="Take this event out of the graph?"
                description="Its node, its participant links in the graph and the comments on this page go. The event stays in Events."
                confirmLabel="Remove from graph"
                onConfirm={() => inGraph.mutate(false, { onSuccess: () => router.push("/events") })}
                isPending={inGraph.isPending}
              />
            </div>
          </div>
          {event.summary && <p className="text-sm leading-relaxed text-foreground">{event.summary}</p>}
        </div>

        <div className="mt-8 flex flex-col gap-10">
          <Section
            id="participants"
            title="Participants"
            icon={<Users size={14} className="text-primary" />}
            action={
              <Button asChild variant="ghost" size="sm" className="h-7 gap-1.5 text-xs font-medium text-primary">
                <Link href={`/graph?seed=${eventId}`}>
                  <Network size={13} /> Full graph
                </Link>
              </Button>
            }
          >
            <div className="space-y-4">
              {participants.length > 0 ? (
                <div className="rounded-lg border border-border px-4 py-2">
                  {participants.map((p) => (
                    <ParticipantRow key={p.id} participant={p} />
                  ))}
                </div>
              ) : (
                <p className="text-xs italic text-muted-foreground">No participants on this event yet.</p>
              )}
              {participants.some((p) => p.entityId) && <EntityGraph focusEntityId={eventId} depth={1} compact />}
            </div>
          </Section>

          <section id="comments" className="scroll-mt-20">
            <div className="rounded-2xl border border-border bg-muted/40 p-5 backdrop-blur-2xl">
              <CommentSection commentableType="entity" commentableId={eventId} />
            </div>
          </section>
        </div>
      </div>

      <EventDetailSheet
        eventId={isEventOpen ? eventId : null}
        onOpenChange={setEventOpen}
        onGone={() => router.push("/events")}
      />
    </div>
  );
}
