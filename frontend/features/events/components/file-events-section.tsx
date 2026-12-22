"use client";

import { Button } from "@/components/ui/button";
import { useEvents } from "@/features/events/api";
import { EventDetailSheet } from "@/features/events/components/event-detail-sheet";
import { categoryMeta, EVENT_TYPE_META } from "@/features/events/components/event-type-meta";
import { FileEventForm } from "@/features/events/components/file-event-form";
import { formatEventStart } from "@/features/events/lib/format";
import { EVENT_FILE_TAGS } from "@/features/events/types";
import { useFile } from "@/features/files/api";
import { cn } from "@/lib/utils";
import { CalendarDays, Plus } from "lucide-react";
import { useState } from "react";

/**
 * Events found in a file, each opening its detail sheet, and a form to add one beside the file. Shown when the
 * file has events or is tagged `event` / `travel`; a tagged file with none opens straight onto the form.
 */
export function FileEventsSection({ fileId }: { fileId: string }) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isAdding, setIsAdding] = useState<boolean | null>(null);
  const { data: file } = useFile(fileId);
  const { data, isPending } = useEvents({ fileId, sortBy: "dateStart", sortOrder: "asc", limit: 50 });
  const events = data?.data ?? [];
  const eventTag = file?.tags.find((tag) => tag in EVENT_FILE_TAGS);
  if (!file || isPending || (events.length === 0 && !eventTag)) return null;
  const showForm = isAdding ?? events.length === 0;

  return (
    <section className="space-y-2 rounded-xl border border-border/50 bg-muted/60 dark:bg-black/40 p-4">
      <div className="flex items-center gap-2">
        <CalendarDays size={14} className="text-primary" />
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-foreground">Events</h4>
        <span className="ml-auto text-[11px] text-muted-foreground">{data?.total ?? events.length}</span>
        {!showForm && (
          <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" onClick={() => setIsAdding(true)}>
            <Plus /> Add
          </Button>
        )}
      </div>
      {events.length === 0 && !showForm && (
        <p className="text-[11px] text-muted-foreground">Tagged {eventTag}, but no event recorded yet.</p>
      )}
      {events.length > 0 && (
        <ul className="divide-y divide-border/50">
          {events.map((event) => {
            const meta = EVENT_TYPE_META[event.eventType];
            return (
              <li key={event.id}>
                <button
                  type="button"
                  onClick={() => setSelectedId(event.id)}
                  className="flex w-full items-center gap-2.5 py-2 text-left hover:text-foreground"
                >
                  <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", categoryMeta(event.category).dotClass)} />
                  <meta.Icon size={13} className="shrink-0 text-muted-foreground" />
                  <span
                    className={cn(
                      "flex-1 truncate text-xs text-foreground",
                      event.status === "cancelled" && "line-through opacity-60"
                    )}
                  >
                    {event.title}
                  </span>
                  <span className="shrink-0 text-[11px] text-muted-foreground">{formatEventStart(event)}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {showForm && (
        <div className={cn(events.length > 0 && "border-t border-border/50 pt-3")}>
          <FileEventForm
            file={{ id: file.id, datasetId: file.datasetId }}
            eventType={eventTag ? EVENT_FILE_TAGS[eventTag] : undefined}
            isTravelOnly={eventTag === "travel"}
            onCancel={() => setIsAdding(false)}
            onCreated={(eventId) => {
              setIsAdding(false);
              setSelectedId(eventId);
            }}
          />
        </div>
      )}
      <EventDetailSheet eventId={selectedId} onOpenChange={(open) => !open && setSelectedId(null)} />
    </section>
  );
}
