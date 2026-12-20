import { facesService } from "@/features/faces/api";
import type { DetectedFace } from "@/features/faces/types";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { handOff } from "../handoff";

/** Search by a photo: images like it, or the person in it (asking which face when there are several). */
export function usePhotoSearch(datasetIds: string[]) {
  const router = useRouter();
  const [isDetecting, setIsDetecting] = useState(false);
  const [pending, setPending] = useState<{ photo: File; faces: DetectedFace[] } | null>(null);

  const findImages = (photo: File) => {
    handOff({ target: "images", query: "", datasetIds, photo });
    router.push("/images");
  };
  const findFace = (photo: File, face: DetectedFace) => {
    handOff({ target: "faces", query: "", datasetIds, face: { embedding: face.embedding, label: photo.name } });
    router.push("/faces");
  };
  const findPerson = async (photo: File) => {
    setIsDetecting(true);
    try {
      const faces = await facesService.detect(photo);
      if (faces.length === 1) findFace(photo, faces[0]);
      else if (faces.length) setPending({ photo, faces });
      else toast.error("No face was found in this photo.");
    } catch {
      toast.error("The photo couldn’t be checked for faces.");
    } finally {
      setIsDetecting(false);
    }
  };

  return { findImages, findFace, findPerson, isDetecting, pending, clearPending: () => setPending(null) };
}
