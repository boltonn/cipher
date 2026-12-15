"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { CopyableId } from "@/components/copyable-id";
import { DatePicker } from "@/components/date-picker";
import { ProvenanceTagsInput } from "@/features/tags/components/provenance-tags-input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { FileViewer } from "@/features/files/components/file-viewer";
import {
  useAddParticipant,
  useAddPlace,
  useDeleteEvent,
  useEvent,
  useEventInGraph,
  useRemoveParticipant,
  useRemovePlace,
  useUpdateEvent,
} from "@/features/events/api";
import { useLocalStorageState } from "@/hooks/use-local-storage-state";
import { EVENT_STATUS_LABELS, EVENT_TYPE_META, categoryMeta } from "@/features/events/components/event-type-meta";
import { buildDetails, detailFieldsFor, detailsToFormValues } from "@/features/events/lib/details";
import { formatDateRange, formatEventStart } from "@/features/events/lib/format";
import {
  EVENT_STATUSES,
  EVENT_TYPES,
  type EventParticipant,
  type EventPlace,
  type EventType,
  type EventUpdatePayload,
  type EventWithLinks,
  type ParticipantRole,
  type PlaceRole,
} from "@/features/events/types";
import { cn, humanize } from "@/lib/utils";
import { format } from "date-fns";
import {
  BadgeCheck,
  CalendarClock,
  FileText,
  Info,
  Loader2,
  Lock,
  MapPin,
  MapPinPlus,
  PanelRight,
  Pencil,
  Repeat,
  Sparkles,
  Trash2,
  Unlink,
  UserRoundPlus,
  Users,
  Waypoints,
  X,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { TagChips } from "@/features/tags/components/tag-chips";

interface EventDetailSheetProps {
  eventId: string | null;
  onOpenChange: (open: boolean) => void;
  /** the page behind is about this event's graph node: called once it's marked invalid or taken out of the graph */
  onGone?: () => void;
}

const HIDDEN_DETAIL_KEYS = new Set(["kind"]);
const DATE_PRECISIONS = ["exact", "day", "month", "year", "approximate"] as const;
const PARTICIPANT_ROLES: ParticipantRole[] = ["attendee", "organizer", "host", "guest", "traveler"];
const PLACE_ROLES: PlaceRole[] = ["venue", "origin", "destination"];
const NONE = "__none__";

export function EventDetailSheet({ eventId, onOpenChange, onGone }: EventDetailSheetProps) {
  const { data: event, isPending } = useEvent(eventId ?? undefined);

  const [editing, setEditing] = useState(false);
  const [showSource, setShowSource] = useLocalStorageState<boolean>("events:showSource", false);
  // Leave edit mode whenever a different event is opened (adjust-state-during-render).
  const [prevId, setPrevId] = useState(eventId);
  if (eventId !== prevId) {
    setPrevId(eventId);
    setEditing(false);
  }

  const hasFile = !!event?.fileId;
  const sourceOpen = showSource && hasFile;

  const panel =
    isPending || !event ? (
      <div className="space-y-4 p-6">
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-24 w-full" />
      </div>
    ) : editing ? (
      <EventEditForm
        event={event}
        onClose={() => setEditing(false)}
        hasFile={hasFile}
        sourceOpen={sourceOpen}
        onToggleSource={() => setShowSource((v) => !v)}
      />
    ) : (
      <EventReadView
        event={event}
        onEdit={() => setEditing(true)}
        onInvalid={() => (onGone ? onGone() : onOpenChange(false))}
        onRemovedFromGraph={onGone}
        hasFile={hasFile}
        sourceOpen={sourceOpen}
        onToggleSource={() => setShowSource((v) => !v)}
      />
    );

  return (
    <Sheet open={!!eventId} onOpenChange={onOpenChange}>
      <SheetContent
        className={cn(
          "gap-0 overflow-hidden p-0",
          // shadcn caps the right sheet at `data-[side=right]:sm:max-w-sm`; override
          // with the same variant prefix so tailwind-merge actually wins.
          sourceOpen ? "data-[side=right]:w-[92vw] data-[side=right]:sm:max-w-6xl" : "data-[side=right]:sm:max-w-md"
        )}
      >
        {sourceOpen && event?.fileId ? (
          <div className="flex h-full">
            <div className="min-w-0 flex-1">
              <FileViewer fileId={event.fileId} className="h-full" />
            </div>
            <div className="w-[27rem] shrink-0 overflow-y-auto border-l border-border">{panel}</div>
          </div>
        ) : (
          <div className="h-full overflow-y-auto">{panel}</div>
        )}
      </SheetContent>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ read view */

function EventReadView({
  event,
  onEdit,
  onInvalid,
  onRemovedFromGraph,
  hasFile,
  sourceOpen,
  onToggleSource,
}: {
  event: EventWithLinks;
  onEdit: () => void;
  onInvalid: () => void;
  onRemovedFromGraph?: () => void;
  hasFile: boolean;
  sourceOpen: boolean;
  onToggleSource: () => void;
}) {
  const update = useUpdateEvent(event.id);
  const markInvalid = useDeleteEvent(onInvalid);
  const dateRange = formatDateRange(event);
  const hasLabels = event.categories.length > 0 || event.tags.length > 0;
  return (
    <div className="flex min-h-full flex-col">
      <SheetHeader className="gap-3 border-b border-border px-6 pt-5 pb-4 pr-12">
        <div className="flex flex-wrap items-center gap-1.5">
          <TypeBadge eventType={event.eventType} category={event.category} />
          <Badge variant="outline" className="h-6 px-2 text-[11px] font-medium text-muted-foreground">
            {EVENT_STATUS_LABELS[event.status]}
          </Badge>
          {event.isVerified ? (
            <Badge variant="outline" className="h-6 gap-1 border-primary/40 px-2 text-[11px] text-primary">
              <BadgeCheck size={12} /> Verified
            </Badge>
          ) : event.extractor === "llm" ? (
            <Badge
              variant="outline"
              className="h-6 gap-1 border-annotation/40 bg-annotation/10 px-2 text-[11px] text-annotation"
              title={event.extractionModel ?? undefined}
            >
              <Sparkles size={12} /> AI-extracted
            </Badge>
          ) : null}
        </div>
        <div className="space-y-1">
          <SheetTitle
            className={cn(
              "text-lg leading-snug font-semibold",
              event.status === "cancelled" && "line-through opacity-60"
            )}
          >
            {event.title}
          </SheetTitle>
          <SheetDescription className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-sm">
            <CalendarClock size={14} className="shrink-0" />
            {formatEventStart(event)}
            {dateRange && <span>· {dateRange}</span>}
            {event.timezone && <span className="text-muted-foreground/70">({event.timezone})</span>}
            {event.recurrenceRule && (
              <span className="flex items-center gap-1 text-muted-foreground/70" title={event.recurrenceRule}>
                <Repeat size={12} /> Recurring
              </span>
            )}
          </SheetDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" className="h-8 gap-1.5 text-xs" onClick={onEdit}>
            <Pencil size={13} /> Edit
          </Button>
          <SourceToggle hasFile={hasFile} sourceOpen={sourceOpen} onToggle={onToggleSource} />
          <GraphMembership event={event} onRemoved={onRemovedFromGraph} />
        </div>
      </SheetHeader>

      <div className="flex-1 space-y-6 px-6 py-5">
        {event.summary && <p className="text-sm leading-relaxed text-foreground/90">{event.summary}</p>}

        {event.places.length > 0 && (
          <DetailBlock icon={<MapPin size={14} />} title="Places">
            {event.places.map((p) => (
              <PlaceRow key={p.id} place={p} />
            ))}
          </DetailBlock>
        )}

        {event.participants.length > 0 && (
          <DetailBlock icon={<Users size={14} />} title="People">
            {event.participants.map((p) => (
              <ParticipantRow key={p.id} participant={p} />
            ))}
          </DetailBlock>
        )}

        {event.details && <TypedDetails details={event.details} />}

        {hasLabels && (
          <DetailBlock title="Labels">
            <FactRow label="Tags">
              <div className="flex flex-wrap gap-1">
                {event.categories.map((category) => (
                  <Badge
                    key={category}
                    variant="outline"
                    className="h-6 border-border bg-muted/40 px-2 text-xs font-normal text-muted-foreground"
                  >
                    {category}
                  </Badge>
                ))}
                <TagChips tags={event.tags} targetType="event" className="contents" />
              </div>
            </FactRow>
          </DetailBlock>
        )}

        {event.notes && (
          <DetailBlock title="Notes">
            <p className="text-sm leading-relaxed text-muted-foreground">{event.notes}</p>
          </DetailBlock>
        )}

        <DetailBlock icon={<FileText size={14} />} title="Source">
          {event.fileId && (
            <FactRow label="File">
              <div className="flex min-w-0 items-center gap-3">
                <Link href={`/files/${event.fileId}?from=/events`} className="shrink-0 text-primary hover:underline">
                  Open file
                </Link>
                <CopyableId id={event.fileId} className="min-w-0" />
              </div>
            </FactRow>
          )}
          <FactRow label="Extracted by">
            {extractorLabel(event.extractor)}
            {event.extractionModel && <span className="text-muted-foreground"> · {event.extractionModel}</span>}
          </FactRow>
          {event.confidence != null && <FactRow label="Confidence">{Math.round(event.confidence * 100)}%</FactRow>}
          {event.sensitivity && (
            <FactRow label="Sensitivity">
              <span className="flex items-center gap-1.5 capitalize">
                <Lock size={12} className="text-muted-foreground" />
                {event.sensitivity}
              </span>
            </FactRow>
          )}
          {event.uid && (
            <FactRow label="Calendar UID">
              <span className="font-mono text-xs break-all text-muted-foreground">{event.uid}</span>
            </FactRow>
          )}
        </DetailBlock>
      </div>

      <div className="sticky bottom-0 flex items-center justify-between gap-2 border-t border-border bg-background px-6 py-3">
        <ConfirmDialog
          trigger={
            <Button
              size="sm"
              variant="ghost"
              className="h-8 gap-1.5 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
            >
              <Trash2 size={13} /> Mark invalid
            </Button>
          }
          title="Mark this event invalid?"
          description="Not a real event — it is deleted along with its participants and places. The source file is kept."
          confirmLabel="Mark invalid"
          onConfirm={() => markInvalid.mutate(event.id)}
          isPending={markInvalid.isPending}
        />
        {!event.isVerified && (
          <Button
            size="sm"
            className="h-8 gap-1.5 text-xs"
            disabled={update.isPending}
            onClick={() => update.mutate({ isVerified: true })}
          >
            <BadgeCheck size={13} /> Mark verified
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * Events are not graph nodes until an analyst adds one: it becomes an `event` entity (same id)
 * joined to its resolved participants by `participantIn`, e.g. to follow who was there.
 */
function GraphMembership({ event, onRemoved }: { event: EventWithLinks; onRemoved?: () => void }) {
  const inGraph = useEventInGraph(event.id);
  if (!event.isInGraph) {
    return (
      <Button
        size="sm"
        variant="outline"
        className="h-8 gap-1.5 text-xs"
        disabled={inGraph.isPending}
        onClick={() => inGraph.mutate(true)}
        title="Make this event a node in the graph, joined to its participants"
      >
        <Waypoints size={13} /> Add to graph
      </Button>
    );
  }
  return (
    <>
      <Button asChild size="sm" variant="outline" className="h-8 gap-1.5 text-xs">
        <Link href={`/entities/${event.id}`}>
          <Waypoints size={13} /> In graph
        </Link>
      </Button>
      <ConfirmDialog
        trigger={
          <Button size="sm" variant="ghost" className="h-8 gap-1.5 text-xs text-muted-foreground">
            <Unlink size={13} /> Remove from graph
          </Button>
        }
        title="Take this event out of the graph?"
        description="Its node, its participant links in the graph and the comments on its entity page go. The event stays in Events."
        confirmLabel="Remove from graph"
        onConfirm={() => inGraph.mutate(false, { onSuccess: onRemoved })}
        isPending={inGraph.isPending}
      />
    </>
  );
}

function extractorLabel(extractor: string | null): string {
  if (extractor === "llm") return "AI model";
  if (extractor === "ics") return "Calendar file";
  return extractor ? humanize(extractor) : "Added by hand";
}

/* ------------------------------------------------------------------ edit form */

const dateOf = (iso: string | null) => (iso ? iso : "");
const timeOf = (iso: string | null) => (iso ? format(new Date(iso), "HH:mm") : "");

function combine(dateIso: string, time: string, allDay: boolean): string | null {
  if (!dateIso) return null;
  const datePart = dateIso.slice(0, 10);
  if (allDay || !time) return `${datePart}T00:00:00.000Z`;
  const d = new Date(`${datePart}T${time}`);
  return Number.isNaN(d.getTime()) ? `${datePart}T00:00:00.000Z` : d.toISOString();
}

function EventEditForm({
  event,
  onClose,
  hasFile,
  sourceOpen,
  onToggleSource,
}: {
  event: EventWithLinks;
  onClose: () => void;
  hasFile: boolean;
  sourceOpen: boolean;
  onToggleSource: () => void;
}) {
  const update = useUpdateEvent(event.id, onClose);

  const [title, setTitle] = useState(event.title);
  const [eventType, setEventType] = useState<EventType>(event.eventType);
  const [status, setStatus] = useState(event.status);
  const [datePrecision, setDatePrecision] = useState(event.datePrecision);
  const [summary, setSummary] = useState(event.summary ?? "");
  const [notes, setNotes] = useState(event.notes ?? "");
  const [timezone, setTimezone] = useState(event.timezone ?? "");
  const [isAllDay, setIsAllDay] = useState(event.isAllDay);
  const [startDate, setStartDate] = useState(dateOf(event.dateStart));
  const [startTime, setStartTime] = useState(timeOf(event.dateStart));
  const [endDate, setEndDate] = useState(dateOf(event.dateEnd));
  const [endTime, setEndTime] = useState(timeOf(event.dateEnd));
  const [tags, setTags] = useState<string[]>(event.tags);
  const [detailValues, setDetailValues] = useState<Record<string, string>>(detailsToFormValues(event.details));

  const detailFields = detailFieldsFor(eventType);
  const titleError = title.trim() ? undefined : "Title is required";

  // Sensitivity and source labels are raw source metadata (iCalendar CLASS /
  // CATEGORIES) -- not analyst-editable, so they're shown read-only below and
  // never appear in the update payload.
  const save = () => {
    if (titleError) return;
    const payload: EventUpdatePayload = {
      title: title.trim(),
      eventType,
      status,
      datePrecision,
      summary: summary.trim() || null,
      notes: notes.trim() || null,
      timezone: timezone.trim() || null,
      isAllDay,
      dateStart: combine(startDate, startTime, isAllDay) ?? event.dateStart,
      dateEnd: combine(endDate, endTime, isAllDay),
      tags,
      details: buildDetails(eventType, detailValues) as EventUpdatePayload["details"],
    };
    update.mutate(payload);
  };

  return (
    <>
      <SheetHeader className="gap-1 border-b border-border px-6 pt-5 pb-4 pr-12">
        <div className="flex items-center justify-between gap-2">
          <SheetTitle className="text-lg font-semibold">Edit event</SheetTitle>
          <SourceToggle hasFile={hasFile} sourceOpen={sourceOpen} onToggle={onToggleSource} />
        </div>
        <SheetDescription className="text-xs">
          Calendar colour follows the type; confidence and source fields stay read-only.
        </SheetDescription>
      </SheetHeader>

      <div className="space-y-5 px-6 py-5">
        <LabeledField label="Title" invalid={!!titleError}>
          <Input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            aria-invalid={!!titleError}
            className="bg-muted/40 text-sm"
          />
          {titleError && <p className="mt-1 text-[11px] text-destructive">{titleError}</p>}
        </LabeledField>

        <div className="grid grid-cols-2 gap-x-3 gap-y-5">
          <LabeledField label="Type">
            <Select value={eventType} onValueChange={(v) => setEventType(v as EventType)}>
              <SelectTrigger className="h-9 w-full bg-muted/40 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {EVENT_TYPES.map((t) => {
                  const meta = EVENT_TYPE_META[t];
                  return (
                    <SelectItem key={t} value={t} className="text-sm">
                      <span className="flex items-center gap-2">
                        <meta.Icon size={13} className="text-muted-foreground" />
                        {meta.label}
                      </span>
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>
          </LabeledField>

          <LabeledField label="Status">
            <Select value={status} onValueChange={(v) => setStatus(v as typeof status)}>
              <SelectTrigger className="h-9 w-full bg-muted/40 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {EVENT_STATUSES.map((s) => (
                  <SelectItem key={s} value={s} className="text-sm">
                    {EVENT_STATUS_LABELS[s]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </LabeledField>
        </div>

        <div className="grid grid-cols-2 gap-x-3 gap-y-5">
          <LabeledField label="Starts">
            <DatePicker value={startDate || undefined} onChange={(d) => setStartDate(d ?? "")} />
            {!isAllDay && (
              <div className="mt-1">
                <Input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} />
              </div>
            )}
          </LabeledField>
          <LabeledField label="Ends">
            <DatePicker value={endDate || undefined} onChange={(d) => setEndDate(d ?? "")} />
            {!isAllDay && (
              <div className="mt-1">
                <Input type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} />
              </div>
            )}
          </LabeledField>
        </div>

        <div className="flex items-center gap-3">
          <label className="flex h-9 w-fit shrink-0 items-center gap-2 text-xs text-muted-foreground">
            <Switch checked={isAllDay} onCheckedChange={setIsAllDay} />
            All day
          </label>
          <LabeledField label="Timezone (IANA)" className="flex-1">
            <Input
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              placeholder="America/New_York"
              className="h-9 bg-muted/40 text-sm"
            />
          </LabeledField>
        </div>

        <LabeledField label="Date precision" className="max-w-[calc(50%-0.375rem)]">
          <Select value={datePrecision} onValueChange={(v) => setDatePrecision(v as typeof datePrecision)}>
            <SelectTrigger className="h-9 w-full bg-muted/40 text-sm">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {DATE_PRECISIONS.map((p) => (
                <SelectItem key={p} value={p} className="text-sm">
                  {roleLabel(p)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </LabeledField>

        <LabeledField label="Summary">
          <Textarea
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            className="min-h-16 bg-muted/40 text-sm"
          />
        </LabeledField>

        {detailFields.length > 0 && (
          <div>
            <SectionHeading>Details</SectionHeading>
            <div className="grid grid-cols-2 gap-x-3 gap-y-5">
              {detailFields.map((f) => (
                <LabeledField key={f.name} label={f.label}>
                  {f.kind === "select" ? (
                    <Select
                      value={detailValues[f.name] ?? NONE}
                      onValueChange={(v) => setDetailValues((prev) => ({ ...prev, [f.name]: v === NONE ? "" : v }))}
                    >
                      <SelectTrigger className="h-9 w-full bg-muted/40 text-sm">
                        <SelectValue placeholder="—" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={NONE} className="text-sm">
                          —
                        </SelectItem>
                        {(f.options ?? []).map((o) => (
                          <SelectItem key={o} value={o} className="text-sm">
                            {humanize(o)}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <Input
                      value={detailValues[f.name] ?? ""}
                      inputMode={f.kind === "text" ? undefined : "decimal"}
                      onChange={(e) => setDetailValues((prev) => ({ ...prev, [f.name]: e.target.value }))}
                      className="h-9 bg-muted/40 text-sm"
                    />
                  )}
                </LabeledField>
              ))}
            </div>
          </div>
        )}

        <LabeledField label="Tags">
          <ProvenanceTagsInput
            target={{ targetType: "event", targetId: event.id }}
            value={tags}
            onChange={setTags}
            placeholder="Add a tag…"
          />
        </LabeledField>

        <LabeledField label="Notes">
          <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} className="min-h-16 bg-muted/40 text-sm" />
        </LabeledField>

        <SourceMeta event={event} />

        <LinkEditor event={event} />

        {update.isError && (
          <Alert variant="destructive">
            <AlertDescription>{(update.error as Error).message || "Failed to save the event"}</AlertDescription>
          </Alert>
        )}

        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button variant="ghost" onClick={onClose} className="text-muted-foreground">
            Cancel
          </Button>
          <Button onClick={save} disabled={update.isPending || !!titleError} className="gap-2">
            {update.isPending && <Loader2 size={14} className="animate-spin" />}
            Save
          </Button>
        </div>
      </div>
    </>
  );
}

/* ------------------------------------------------------ participants + places */

function LinkEditor({ event }: { event: EventWithLinks }) {
  const addParticipant = useAddParticipant(event.id);
  const removeParticipant = useRemoveParticipant(event.id);
  const addPlace = useAddPlace(event.id);
  const removePlace = useRemovePlace(event.id);

  const [pRole, setPRole] = useState<ParticipantRole>("attendee");
  const [pEntityId, setPEntityId] = useState<string>();
  const [pEntityName, setPEntityName] = useState<string>();
  const [pName, setPName] = useState("");

  const [plRole, setPlRole] = useState<PlaceRole>("venue");
  const [plLocId, setPlLocId] = useState<string>();
  const [plLocName, setPlLocName] = useState<string>();
  const [plText, setPlText] = useState("");

  const submitParticipant = () => {
    if (!pEntityId && !pName.trim()) return;
    addParticipant.mutate(
      { entityId: pEntityId ?? null, rawName: pEntityId ? null : pName.trim(), role: pRole },
      {
        onSuccess: () => {
          setPEntityId(undefined);
          setPEntityName(undefined);
          setPName("");
        },
      }
    );
  };

  const submitPlace = () => {
    if (!plLocId && !plText.trim()) return;
    addPlace.mutate(
      { locationId: plLocId ?? null, rawText: plLocId ? null : plText.trim(), role: plRole },
      {
        onSuccess: () => {
          setPlLocId(undefined);
          setPlLocName(undefined);
          setPlText("");
        },
      }
    );
  };

  return (
    <div className="space-y-5">
      <div>
        <SectionHeading>People</SectionHeading>
        <ul className="space-y-1">
          {event.participants.map((p) => (
            <li key={p.id} className="flex items-center gap-2 text-sm">
              <span className="w-24 shrink-0 text-xs text-muted-foreground">{roleLabel(p.role)}</span>
              <span className="flex-1 truncate text-foreground/90">
                {p.rawName ?? p.rawEmail ?? p.entityId ?? "Unknown"}
              </span>
              <RemoveBtn onClick={() => removeParticipant.mutate(p.id)} />
            </li>
          ))}
        </ul>
        <div className="mt-2 flex items-center gap-2">
          <Select value={pRole} onValueChange={(v) => setPRole(v as ParticipantRole)}>
            <SelectTrigger className="h-8 w-28 bg-muted/40 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PARTICIPANT_ROLES.map((r) => (
                <SelectItem key={r} value={r} className="text-xs">
                  {roleLabel(r)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <div className="flex-1">
            <EntityPicker
              value={pEntityId}
              valueName={pEntityName}
              entityTypes={["person", "organization"]}
              datasetIds={event.datasetId ? [event.datasetId] : undefined}
              placeholder="Link a person / org…"
              onSelect={(id, name) => {
                setPEntityId(id);
                setPEntityName(name);
              }}
            />
          </div>
        </div>
        {!pEntityId && (
          <div className="mt-1.5 flex items-center gap-2">
            <Input
              value={pName}
              onChange={(e) => setPName(e.target.value)}
              placeholder="…or a plain name"
              className="h-8 bg-muted/40 text-xs"
            />
          </div>
        )}
        <Button
          size="sm"
          variant="outline"
          className="mt-2 h-7 gap-1 text-xs"
          disabled={addParticipant.isPending || (!pEntityId && !pName.trim())}
          onClick={submitParticipant}
        >
          <UserRoundPlus size={12} /> Add person
        </Button>
      </div>

      <div>
        <SectionHeading>Places</SectionHeading>
        <ul className="space-y-1">
          {event.places.map((p) => (
            <li key={p.id} className="flex items-center gap-2 text-sm">
              <span className="w-24 shrink-0 text-xs text-muted-foreground">{roleLabel(p.role)}</span>
              <span className="flex-1 truncate text-foreground/90">{p.rawText ?? p.locationId ?? "Unnamed place"}</span>
              <RemoveBtn onClick={() => removePlace.mutate(p.id)} />
            </li>
          ))}
        </ul>
        <div className="mt-2 flex items-center gap-2">
          <Select value={plRole} onValueChange={(v) => setPlRole(v as PlaceRole)}>
            <SelectTrigger className="h-8 w-28 bg-muted/40 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PLACE_ROLES.map((r) => (
                <SelectItem key={r} value={r} className="text-xs">
                  {roleLabel(r)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <div className="flex-1">
            <EntityPicker
              value={plLocId}
              valueName={plLocName}
              entityTypes={["location"]}
              datasetIds={event.datasetId ? [event.datasetId] : undefined}
              placeholder="Link a location…"
              onSelect={(id, name) => {
                setPlLocId(id);
                setPlLocName(name);
              }}
            />
          </div>
        </div>
        {!plLocId && (
          <div className="mt-1.5 flex items-center gap-2">
            <Input
              value={plText}
              onChange={(e) => setPlText(e.target.value)}
              placeholder="…or plain text"
              className="h-8 bg-muted/40 text-xs"
            />
          </div>
        )}
        <Button
          size="sm"
          variant="outline"
          className="mt-2 h-7 gap-1 text-xs"
          disabled={addPlace.isPending || (!plLocId && !plText.trim())}
          onClick={submitPlace}
        >
          <MapPinPlus size={12} /> Add place
        </Button>
      </div>
    </div>
  );
}

function RemoveBtn({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Remove"
      className="shrink-0 rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
    >
      <X size={12} />
    </button>
  );
}

/* ---------------------------------------------------------- labeled field */

/**
 * Notches the label into the top border of its control instead of stacking
 * it above with a gap — that way there's no ambiguity about whether the
 * label belongs to the field below it or the one above (see the space-y
 * rhythm on the surrounding form, which is free to breathe since labels no
 * longer consume their own line).
 */
function LabeledField({
  label,
  hint,
  invalid = false,
  className,
  children,
}: {
  label: string;
  /** Short explainer shown on hover of an info glyph next to the label, for fields whose meaning isn't self-evident. */
  hint?: string;
  invalid?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("relative", className)}>
      <span
        className={cn(
          "pointer-events-none absolute top-0 left-2.5 z-10 flex -translate-y-1/2 items-center gap-1 bg-background px-1 text-[11px] leading-none font-medium tracking-wide uppercase",
          invalid ? "text-destructive" : "text-muted-foreground"
        )}
      >
        {label}
        {hint && (
          <Tooltip delayDuration={200}>
            <TooltipTrigger asChild>
              <span className="pointer-events-auto text-muted-foreground/70 normal-case tracking-normal hover:text-foreground">
                <Info size={10} />
              </span>
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-56 text-xs normal-case tracking-normal">
              {hint}
            </TooltipContent>
          </Tooltip>
        )}
      </span>
      {children}
    </div>
  );
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-3 flex items-center gap-2 pt-1 text-[11px] font-semibold tracking-wide text-foreground/70 uppercase">
      <span className="shrink-0">{children}</span>
      <span className="h-px flex-1 bg-border" />
    </div>
  );
}

/* --------------------------------------------------------------- source meta */

/**
 * Read-only strip for fields that come straight from the source (extractor,
 * confidence, iCalendar CLASS/CATEGORIES) -- distinct from `tags`, which is
 * the analyst's own editable field. See `LabeledField`'s lock-icon fields
 * above for the same "this isn't yours to change" affordance on a single field.
 */
function SourceMeta({ event }: { event: EventWithLinks }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-md border border-border/60 bg-muted/20 px-3 py-2 text-[11px] text-muted-foreground">
      <span className="flex items-center gap-1 font-medium tracking-wide text-muted-foreground/70 uppercase">
        <Lock size={10} /> Source
      </span>
      <span>
        {extractorLabel(event.extractor)}
        {event.extractionModel && ` · ${event.extractionModel}`}
      </span>
      {event.confidence != null && <span>{Math.round(event.confidence * 100)}% conf</span>}
      {event.sensitivity && <span className="capitalize">{event.sensitivity}</span>}
      {event.categories.map((c) => (
        <Badge
          key={c}
          variant="outline"
          className="h-5 border-border/60 bg-transparent px-1.5 text-[11px] font-normal text-muted-foreground"
        >
          {c}
        </Badge>
      ))}
    </div>
  );
}

/* --------------------------------------------------------- shared read bits */

function SourceToggle({
  hasFile,
  sourceOpen,
  onToggle,
}: {
  hasFile: boolean;
  sourceOpen: boolean;
  onToggle: () => void;
}) {
  if (!hasFile) return null;
  return (
    <Button
      size="sm"
      variant={sourceOpen ? "secondary" : "outline"}
      className="h-8 gap-1.5 text-xs"
      onClick={onToggle}
      title={sourceOpen ? "Hide the source file" : "Show the source file alongside"}
    >
      <PanelRight size={13} /> {sourceOpen ? "Hide source" : "Show source"}
    </Button>
  );
}

export function TypeBadge({ eventType, category }: { eventType: keyof typeof EVENT_TYPE_META; category: string }) {
  const cat = categoryMeta(category);
  const meta = EVENT_TYPE_META[eventType];
  return (
    <Badge
      variant="outline"
      title="Type · the calendar colour follows the category this type maps to"
      className={cn(
        "h-6 gap-1.5 px-2 text-[11px] font-bold uppercase tracking-wide",
        cat.bgClass,
        cat.textClass,
        cat.borderClass
      )}
    >
      <meta.Icon size={11} />
      {meta.label}
    </Badge>
  );
}

function DetailBlock({ icon, title, children }: { icon?: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
        {icon}
        {title}
      </h3>
      <dl className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">{children}</dl>
    </section>
  );
}

function FactRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="pt-px text-xs leading-5 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 leading-5 text-foreground/90">{children}</dd>
    </>
  );
}

const roleLabel = (role: string) => {
  const text = humanize(role);
  return text.charAt(0).toUpperCase() + text.slice(1);
};

function PlaceRow({ place }: { place: EventPlace }) {
  const label = place.rawText ?? "Unnamed place";
  return (
    <FactRow label={roleLabel(place.role)}>
      {place.locationId ? (
        <Link href={`/locations?focus=${place.locationId}`} className="text-foreground hover:text-primary">
          {label}
        </Link>
      ) : (
        label
      )}
    </FactRow>
  );
}

export function ParticipantRow({ participant }: { participant: EventParticipant }) {
  const label = participant.rawName ?? participant.rawEmail ?? "Unknown";
  const notes = [
    participant.isResource ? "resource" : null,
    participant.rsvpStatus && participant.rsvpStatus !== "needs-action" ? humanize(participant.rsvpStatus) : null,
  ].filter(Boolean);
  return (
    <FactRow label={roleLabel(participant.role)}>
      <span className="flex flex-wrap items-baseline gap-x-2">
        {participant.entityId ? (
          <Link href={`/entities/${participant.entityId}`} className="text-foreground hover:text-primary">
            {label}
          </Link>
        ) : (
          <span>{label}</span>
        )}
        {participant.rawName && participant.rawEmail && (
          <span className="truncate text-xs text-muted-foreground">{participant.rawEmail}</span>
        )}
        {notes.length > 0 && <span className="text-xs text-muted-foreground">{notes.join(" · ")}</span>}
      </span>
    </FactRow>
  );
}

function TypedDetails({ details }: { details: Record<string, unknown> }) {
  const entries = Object.entries(details).filter(([k, v]) => !HIDDEN_DETAIL_KEYS.has(k) && v != null && v !== "");
  if (entries.length === 0) return null;
  return (
    <DetailBlock title="Details">
      {entries.map(([k, v]) => (
        <FactRow key={k} label={roleLabel(k)}>
          {String(v)}
        </FactRow>
      ))}
    </DetailBlock>
  );
}
