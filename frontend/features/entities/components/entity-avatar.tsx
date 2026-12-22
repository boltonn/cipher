"use client";

import { emblemsService } from "@/features/emblems/api";
import { canHaveEmblem } from "@/features/emblems/components/entity-avatar";
import { useEmblemAvatars } from "@/features/emblems/hooks/use-emblems";
import { facesService } from "@/features/faces/api";
import { usePersonAvatars } from "@/features/persons/hooks/use-persons";
import { cn } from "@/lib/utils";
import { useMemo, type ReactNode } from "react";

/** The picture standing for an entity: an organization's or club's emblem, a person's face. */
export interface EntityPicture {
  kind: "emblem" | "face";
  id: string;
}

/** Pictures for a list of entities: one emblem request and one face request, whatever the list's size. */
export function useEntityAvatars(entities: { id: string; entityType: string }[]): Record<string, EntityPicture> {
  const { data: emblems } = useEmblemAvatars(entities.filter((e) => canHaveEmblem(e.entityType)).map((e) => e.id));
  const { data: faces } = usePersonAvatars(entities.filter((e) => e.entityType === "person").map((e) => e.id));
  return useMemo(
    () => ({
      ...Object.fromEntries(
        Object.entries(emblems ?? {}).map(([id, emblemId]) => [id, { kind: "emblem", id: emblemId }])
      ),
      ...Object.fromEntries(Object.entries(faces ?? {}).map(([id, faceId]) => [id, { kind: "face", id: faceId }])),
    }),
    [emblems, faces]
  );
}

/** An entity's picture (emblem: whole mark on a square; face: round crop), else `fallback`. */
export function EntityPictureImage({
  picture,
  fallback = null,
  className,
}: {
  picture: EntityPicture | undefined;
  fallback?: ReactNode;
  className?: string;
}) {
  if (!picture) return <>{fallback}</>;
  const isFace = picture.kind === "face";
  return (
    // eslint-disable-next-line @next/next/no-img-element -- authenticated API image, resized server-side
    <img
      src={isFace ? facesService.getFaceThumbnailUrl(picture.id) : emblemsService.getThumbnailUrl(picture.id, 96)}
      alt=""
      className={cn(
        "shrink-0 bg-background",
        isFace ? "rounded-full object-cover" : "rounded-sm object-contain",
        className,
        // a face stays round in a wide slot (wide slots keep wordmark logos legible)
        isFace && "aspect-square w-auto"
      )}
    />
  );
}

/** One entity's picture, else its icon. For lists, call `useEntityAvatars` once and use `EntityPictureImage`. */
export function EntityAvatar({
  entityId,
  entityType,
  fallback,
  className,
}: {
  entityId: string;
  entityType: string;
  fallback: ReactNode;
  className?: string;
}) {
  const pictures = useEntityAvatars([{ id: entityId, entityType }]);
  return <EntityPictureImage picture={pictures[entityId]} fallback={fallback} className={className} />;
}
