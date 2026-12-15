"use client";

import { useEvents } from "@/features/events/api";
import { EventDetailSheet } from "@/features/events/components/event-detail-sheet";
import { categoryMeta, EVENT_TYPE_META } from "@/features/events/components/event-type-meta";
import { formatEventStart } from "@/features/events/lib/format";
import { cn } from "@/lib/utils";
import { CalendarDays } from "lucide-react";
import { useState } from "react";

/** Events found in a file, each opening its detail sheet. Renders nothing when the file has none. */
export function FileEventsSection({ fileId }: { fileId: string }) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const { data } = useEvents({ fileId, sortBy: "dateStart", sortOrder: "asc", limit: 50 });
  const events = data?.data ?? [];
  if (events.length === 0) return null;

  return (
    <section className="space-y-2 rounded-xl border border-border/50 bg-muted/60 dark:bg-black/40 p-4">
      <div className="flex items-center gap-2">
        <CalendarDays size={14} className="text-primary" />
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-foreground">Events</h4>
        <span className="ml-auto text-[11px] text-muted-foreground">{data?.total ?? events.length}</span>
      </div>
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
      <EventDetailSheet eventId={selectedId} onOpenChange={(open) => !open && setSelectedId(null)} />
    </section>
  );
}
