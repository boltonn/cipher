"use client";

import { DatePicker } from "@/components/date-picker";
import { TimeInput } from "@/components/time-input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { eventsService, useCreateEvent } from "@/features/events/api";
import { EVENT_TYPE_META } from "@/features/events/components/event-type-meta";
import { combineDateTime, eventDate, isDateOnly, precisionFor, toDateTimeInputs } from "@/features/events/lib/format";
import {
  EVENT_TYPES,
  type EventParticipantCreatePayload,
  type EventPlaceCreatePayload,
  type EventSuggestion,
  type EventType,
} from "@/features/events/types";
import { humanErrorMessage } from "@/lib/api-client";
import { cn } from "@/lib/utils";
import { useMutation } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { format } from "date-fns";
import { Loader2, MapPin, Sparkles, UserRound, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { z } from "zod";

const LABEL = "text-[11px] font-medium uppercase tracking-wide text-muted-foreground";
const CONTROL = "h-8 bg-muted/40 text-xs md:text-xs";

const eventSchema = z.object({
  title: z.string().trim().min(1, "Name the event").max(512, "512 characters at most"),
  startDate: z.string().min(1, "Pick when it starts"),
});

type EventErrors = Partial<Record<keyof z.infer<typeof eventSchema>, string>>;

type Draft = {
  title: string;
  eventType: EventType;
  summary: string;
  isAllDay: boolean;
  startDate: string;
  startTime: string;
  endDate: string;
  endTime: string;
  participants: EventParticipantCreatePayload[];
  places: EventPlaceCreatePayload[];
};

const emptyDraft = (eventType: EventType): Draft => ({
  title: "",
  eventType,
  summary: "",
  isAllDay: false,
  startDate: "",
  startTime: "",
  endDate: "",
  endTime: "",
  participants: [],
  places: [],
});

function draftOf(suggestion: EventSuggestion): Draft {
  const dateOnly = isDateOnly({
    isAllDay: !!suggestion.isAllDay,
    datePrecision: suggestion.datePrecision ?? "exact",
  });
  const start = toDateTimeInputs(suggestion.dateStart, dateOnly);
  const end = toDateTimeInputs(suggestion.dateEnd, dateOnly);
  return {
    title: suggestion.title,
    eventType: suggestion.eventType,
    summary: suggestion.summary ?? "",
    isAllDay: !!suggestion.isAllDay,
    startDate: start.date,
    startTime: start.time,
    endDate: end.date,
    endTime: end.time,
    participants: suggestion.participants,
    places: suggestion.places,
  };
}

/**
 * Record an event a file is about, beside the file so it can be read off it. "Suggest from the text" runs the
 * events prompt on the file and fills the form in (amber) for the analyst to check; nothing is stored until saved.
 */
export function FileEventForm({
  file,
  eventType = "meeting",
  isTravelOnly = false,
  onCancel,
  onCreated,
}: {
  file: { id: string; datasetId: string };
  /** Type to start from (e.g. `travel` for a file tagged travel). */
  eventType?: EventType;
  /** Suggest with the travel prompt (trips and stays only). */
  isTravelOnly?: boolean;
  onCancel: () => void;
  /** The new event, to open for linking people and places to entities. */
  onCreated: (eventId: string) => void;
}) {
  const create = useCreateEvent();
  const [draft, setDraft] = useState<Draft>(emptyDraft(eventType));
  const [errors, setErrors] = useState<EventErrors>({});
  const [suggested, setSuggested] = useState<EventSuggestion | null>(null);
  const suggest = useMutation({
    mutationFn: () => eventsService.suggestForFile(file.id, isTravelOnly),
    onSuccess: (suggestions) => {
      if (suggestions.length === 1) pick(suggestions[0]);
    },
  });
  const suggestions = suggest.data ?? [];
  // Re-seed the date pickers (they keep their own typed text) only when a suggestion fills them.
  const pickKey = suggested ? suggestions.indexOf(suggested) : -1;

  const pick = (suggestion: EventSuggestion) => {
    setSuggested(suggestion);
    setDraft(draftOf(suggestion));
    setErrors({});
  };

  const submit = () => {
    const parsed = eventSchema.safeParse(draft);
    if (!parsed.success) {
      setErrors(Object.fromEntries(parsed.error.issues.map((issue) => [issue.path[0], issue.message])) as EventErrors);
      return;
    }
    setErrors({});
    const fromModel = suggested
      ? {
          timezone: suggested.timezone,
          status: suggested.status,
          details: suggested.details?.kind === draft.eventType ? suggested.details : null,
          extractor: suggested.extractor,
          extractionModel: suggested.extractionModel,
          confidence: suggested.confidence,
        }
      : {};
    create.mutate(
      {
        event: {
          ...fromModel,
          datasetIds: [file.datasetId],
          fileId: file.id,
          eventType: draft.eventType,
          title: parsed.data.title,
          summary: draft.summary.trim() || null,
          isAllDay: draft.isAllDay,
          datePrecision: precisionFor(draft.startTime, draft.isAllDay, suggested?.datePrecision),
          dateStart: combineDateTime(draft.startDate, draft.startTime, draft.isAllDay) as string,
          dateEnd: combineDateTime(draft.endDate, draft.endTime, draft.isAllDay),
          isVerified: true,
        },
        participants: draft.participants,
        places: draft.places,
      },
      { onSuccess: (event) => onCreated(event.id) }
    );
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-foreground">New event</span>
        <Button
          size="sm"
          variant="outline"
          className="ml-auto h-8 gap-1.5 border-annotation/40 text-xs text-annotation hover:bg-annotation/10 hover:text-annotation"
          onClick={() => suggest.mutate()}
          disabled={suggest.isPending}
        >
          {suggest.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />}
          {suggest.isPending ? "Reading the text…" : "Suggest from the text"}
        </Button>
      </div>

      {suggest.isError && (
        <Alert variant="destructive">
          <AlertDescription className="text-xs">
            {isAxiosError(suggest.error) ? humanErrorMessage(suggest.error) : "Couldn't read the file"}
          </AlertDescription>
        </Alert>
      )}
      {suggest.isSuccess && suggestions.length === 0 && (
        <p className="text-[11px] text-muted-foreground">The model found no event in the text.</p>
      )}
      {suggestions.length > 1 && (
        <div className="space-y-1">
          <div className="text-[11px] text-muted-foreground">The model found {suggestions.length} events; pick one</div>
          {suggestions.map((suggestion, index) => (
            <button
              key={index}
              type="button"
              onClick={() => pick(suggestion)}
              className={cn(
                "flex w-full items-center gap-2 rounded-md border px-2 py-1.5 text-left text-xs",
                suggested === suggestion
                  ? "border-annotation/60 bg-annotation/10 text-annotation"
                  : "border-border/50 hover:bg-muted"
              )}
            >
              <span className="flex-1 truncate">{suggestion.title}</span>
              <span className="shrink-0 text-muted-foreground">
                {format(
                  eventDate(
                    suggestion.dateStart,
                    isDateOnly({
                      isAllDay: !!suggestion.isAllDay,
                      datePrecision: suggestion.datePrecision ?? "exact",
                    })
                  ),
                  "MMM d, yyyy"
                )}
              </span>
            </button>
          ))}
        </div>
      )}
      {suggested && (
        <p className="flex items-center gap-1.5 text-[11px] text-annotation">
          <Sparkles size={11} className="shrink-0" />
          Filled in by a model. Check each field against the file before saving.
        </p>
      )}

      <FormRow label="Title" htmlFor="file-event-title" error={errors.title}>
        <Input
          id="file-event-title"
          value={draft.title}
          onChange={(e) => setDraft({ ...draft, title: e.target.value })}
          aria-invalid={!!errors.title}
          className={CONTROL}
        />
      </FormRow>
      <FormRow label="Type">
        <Select value={draft.eventType} onValueChange={(v) => setDraft({ ...draft, eventType: v as EventType })}>
          <SelectTrigger className={cn(CONTROL, "w-full")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {EVENT_TYPES.map((t) => {
              const meta = EVENT_TYPE_META[t];
              return (
                <SelectItem key={t} value={t} className="text-xs">
                  <span className="flex items-center gap-2">
                    <meta.Icon size={13} className="text-muted-foreground" />
                    {meta.label}
                  </span>
                </SelectItem>
              );
            })}
          </SelectContent>
        </Select>
      </FormRow>
      <FormRow
        label="Starts"
        error={errors.startDate}
        action={
          <label className="ml-auto flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Switch
              size="sm"
              checked={draft.isAllDay}
              onCheckedChange={(isAllDay) => setDraft({ ...draft, isAllDay })}
            />
            All day
          </label>
        }
      >
        <div className="grid grid-cols-[1fr_7rem] gap-2">
          <DatePicker
            key={`start-${pickKey}`}
            compact
            isCalendarDate
            placeholder="Date"
            className="h-8"
            value={draft.startDate || undefined}
            onChange={(d) => setDraft({ ...draft, startDate: d ?? "" })}
          />
          {!draft.isAllDay && (
            <TimeInput
              compact
              key={`start-time-${pickKey}`}
              aria-label="Start time"
              className="h-8"
              value={draft.startTime}
              onChange={(startTime) => setDraft({ ...draft, startTime })}
            />
          )}
        </div>
      </FormRow>
      <FormRow label="Ends">
        <div className="grid grid-cols-[1fr_7rem] gap-2">
          <DatePicker
            key={`end-${pickKey}`}
            compact
            isCalendarDate
            placeholder="Date"
            className="h-8"
            value={draft.endDate || undefined}
            onChange={(d) => setDraft({ ...draft, endDate: d ?? "" })}
          />
          {!draft.isAllDay && (
            <TimeInput
              compact
              key={`end-time-${pickKey}`}
              aria-label="End time"
              className="h-8"
              value={draft.endTime}
              onChange={(endTime) => setDraft({ ...draft, endTime })}
            />
          )}
        </div>
      </FormRow>
      <FormRow label="Summary" htmlFor="file-event-summary">
        <Textarea
          id="file-event-summary"
          rows={3}
          value={draft.summary}
          onChange={(e) => setDraft({ ...draft, summary: e.target.value })}
          className="min-h-16 bg-muted/40 text-xs md:text-xs"
        />
      </FormRow>

      {(draft.participants.length > 0 || draft.places.length > 0) && (
        <FormRow label="People and places">
          <div className="flex flex-wrap gap-1.5">
            {draft.participants.map((participant, index) => (
              <LinkChip
                key={`p-${index}`}
                icon={<UserRound size={11} />}
                label={participant.rawName ?? participant.rawEmail ?? ""}
                role={participant.role}
                onRemove={() => setDraft({ ...draft, participants: draft.participants.filter((_, i) => i !== index) })}
              />
            ))}
            {draft.places.map((place, index) => (
              <LinkChip
                key={`l-${index}`}
                icon={<MapPin size={11} />}
                label={place.rawText ?? ""}
                role={place.role}
                onRemove={() => setDraft({ ...draft, places: draft.places.filter((_, i) => i !== index) })}
              />
            ))}
          </div>
        </FormRow>
      )}

      <div className="flex items-center gap-2 pt-1">
        <p className="text-[11px] text-muted-foreground">Link people, groups and places once saved.</p>
        <Button size="sm" variant="ghost" className="ml-auto h-8 text-xs" onClick={onCancel}>
          Cancel
        </Button>
        <Button size="sm" className="h-8 text-xs" onClick={submit} disabled={create.isPending}>
          {create.isPending && <Loader2 className="animate-spin" />}
          Save event
        </Button>
      </div>
    </div>
  );
}

/** A small label over its control, with an optional control on the label's right and an error under it. */
function FormRow({
  label,
  htmlFor,
  error,
  action,
  children,
}: {
  label: string;
  htmlFor?: string;
  error?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5" data-invalid={!!error || undefined}>
      <div className="flex h-5 items-center">
        <label htmlFor={htmlFor} className={cn(LABEL, error && "text-destructive")}>
          {label}
        </label>
        {action}
      </div>
      {children}
      {error && <p className="text-[11px] text-destructive">{error}</p>}
    </div>
  );
}

/** A suggested participant or place, in the annotation colour until saved; × drops it. */
function LinkChip({
  icon,
  label,
  role,
  onRemove,
}: {
  icon: ReactNode;
  label: string;
  role: string;
  onRemove: () => void;
}) {
  return (
    <span className="inline-flex h-6 items-center gap-1 rounded-full border border-dashed border-annotation/60 bg-annotation/10 pl-2 pr-1 text-xs text-annotation">
      {icon}
      {label}
      <span className="opacity-70">· {role}</span>
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Remove ${label}`}
        className="rounded-full p-0.5 opacity-70 hover:bg-current/10 hover:opacity-100"
      >
        <X size={11} />
      </button>
    </span>
  );
}
