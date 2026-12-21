"use client";

import { emblemsService } from "@/features/emblems/api";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";
import { cn } from "@/lib/utils";
import type { ReactNode } from "react";

/** An owner's primary emblem as a small picture; `fallback` (its type icon) when it has none. */
export function EmblemAvatar({
  emblemId,
  fallback,
  className,
}: {
  emblemId: string | undefined | null;
  fallback: ReactNode;
  className?: string;
}) {
  if (!emblemId) return <>{fallback}</>;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- authenticated API image, resized server-side
    <img
      src={emblemsService.getThumbnailUrl(emblemId, 96)}
      alt=""
      className={cn("shrink-0 rounded-sm bg-background object-contain", className)}
    />
  );
}

/** Entity types that can own an emblem (organizations, and club groups). */
export const canHaveEmblem = (entityType: string) => entityType === "organization" || entityType === "group";

/** One entity's avatar emblem, else its icon. For lists, call `useEmblemAvatars` once and pass `emblemId`. */
export function EntityAvatar({
  entityId,
  fallback,
  className,
}: {
  entityId: string;
  fallback: ReactNode;
  className?: string;
}) {
  const { data } = useEmblemAvatars([entityId]);
  return <EmblemAvatar emblemId={data?.[entityId]} fallback={fallback} className={className} />;
}
