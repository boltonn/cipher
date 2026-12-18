"use client";

import { Pagination } from "@/components/pagination";
import { RestrictedEvidenceNote, useHasRestrictedEvidence } from "@/features/entities/components/restricted-evidence";
import { Section } from "@/features/entities/components/section";
import { EAGER_FACE_COUNT, FaceCard } from "@/features/faces/components/face-card";
import { PERSON_FACES_PAGE_SIZE, usePersonFaces } from "@/features/faces/hooks/use-person-faces";
import type { FacePublic } from "@/features/faces/types";
import { ImageViewerDialog } from "@/features/images/components/image-viewer-dialog";
import { ScanFace } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

/** Faces assigned to an auto-created person (verified people show them on their own page). */
export function EntityFaces({ personId }: { personId: string }) {
  const router = useRouter();
  const [page, setPage] = useState(1);
  const { data, isFetching } = usePersonFaces(personId, page);
  const faces = data?.data ?? [];
  const [selected, setSelected] = useState<FacePublic | null>(null);
  const index = selected ? faces.findIndex((face) => face.id === selected.id) : -1;
  const hasRestricted = useHasRestrictedEvidence(personId, "face");
  if (faces.length === 0 && !hasRestricted) return null;
  return (
    <Section id="faces" title="Faces" icon={<ScanFace size={14} className="text-primary" />}>
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
        {faces.map((face, position) => (
          <FaceCard
            key={face.id}
            face={face}
            isEager={position < EAGER_FACE_COUNT}
            onExpand={setSelected}
            onFindSimilar={(faceId) => router.push(`/faces?similar=${faceId}`)}
          />
        ))}
      </div>
      <Pagination
        variant="compact"
        showRange
        currentPage={page}
        totalItems={data?.total ?? 0}
        itemsPerPage={PERSON_FACES_PAGE_SIZE}
        onPageChange={setPage}
        isLoading={isFetching}
        className="mt-3 pb-0"
      />
      <RestrictedEvidenceNote entityId={personId} kind="face" className="mt-3" />
      {selected && index >= 0 && (
        <ImageViewerDialog
          imageId={faces[index].imageId}
          focusFaceId={faces[index].id}
          isOpen
          onOpenChange={(open) => !open && setSelected(null)}
          onNext={() => setSelected(faces[Math.min(index + 1, faces.length - 1)])}
          onPrev={() => setSelected(faces[Math.max(index - 1, 0)])}
          hasMore={index < faces.length - 1}
          hasPrev={index > 0}
          onFindSimilarFace={(faceId) => router.push(`/faces?similar=${faceId}`)}
        />
      )}
    </Section>
  );
}
