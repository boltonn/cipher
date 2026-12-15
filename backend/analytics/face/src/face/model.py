import gc
import math
from pathlib import Path

import numpy as np
from insightface.app import FaceAnalysis
from insightface.app.common import Face
from insightface.utils import face_align
from PIL import Image

from cipher.schemas._base.common import ModelDevice, Sex
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.identity.face import FaceAnnotation, FaceLandmarks5
from face.utils.align import is_face_backwards
from face.utils.detection import normalize, unrotate
from face.utils.embedding import normalize as normalize_embedding
from face.utils.quality import face_quality

# The 5-point landmarks (kps) and bbox come from detection itself, not from
# landmark_2d_106/landmark_3d_68, so landmark_2d_106 is never worth loading.
# landmark_3d_68 (pose) and genderage (age/sex) are opt-in via __init__ flags
# since skipping unused sub-models cuts per-image inference from ~206ms to
# ~66ms (measured on an RTX 3090).
BASE_MODULES = ["detection", "recognition"]
# find_portrait: (counter-clockwise turn in degrees, detector input side or None for the model's own)
PORTRAIT_ATTEMPTS: tuple[tuple[int, int | None], ...] = ((0, None), (90, None), (270, None), (180, None), (0, 1280))


class InsightFaceModel:
    """Face detection and analysis model using InsightFace."""

    def __init__(
        self,
        model_dir: Path,
        device: ModelDevice,
        det_thresh: float = 0.3,
        det_size: tuple[int, int] = (640, 640),
        get_pose: bool = False,
        get_age_and_sex: bool = False,
    ):
        if device == ModelDevice.CUDA:
            import onnxruntime

            # pip-installed nvidia-cudnn-cu12/nvidia-cublas-cu12 wheels aren't on
            # LD_LIBRARY_PATH by default; this loads their .so files directly so
            # the CUDAExecutionProvider can find libcudnn without env-var setup.
            onnxruntime.preload_dlls()

        self._batch_recognition = device == ModelDevice.CPU
        self.get_pose = get_pose
        self.get_age_and_sex = get_age_and_sex
        allowed_modules = [
            *BASE_MODULES,
            *(["landmark_3d_68"] if get_pose else []),
            *(["genderage"] if get_age_and_sex else []),
        ]

        providers = ["CPUExecutionProvider"] if device == ModelDevice.CPU else ["CUDAExecutionProvider"]
        self.model = FaceAnalysis(
            root=model_dir, providers=providers, name="buffalo_l", allowed_modules=allowed_modules
        )
        self.model.prepare(ctx_id=0, det_thresh=det_thresh, det_size=det_size)

    def unload(self) -> None:
        """Release the underlying onnxruntime InferenceSessions.

        Each allowed_module owns its own onnxruntime session and thread
        pool; deleting them here (instead of leaving it to interpreter-exit
        GC) lets onnxruntime tear its native semaphores down deterministically,
        which avoids `resource_tracker: leaked semaphore objects` warnings on
        process shutdown.
        """
        del self.model
        gc.collect()

    def standardize(self, face: dict, height: int, width: int) -> FaceAnnotation:
        """Standardize the output of InsightFace to FaceAnnotation schema."""
        # landmarks are allowed to be outside 0-1 range as they are not used for cropping but could be estimates of where the landmarks would be
        annotation: FaceAnnotation = {
            "bbox": dict(
                zip(
                    BoundingBox.model_fields.keys(),
                    normalize(face["bbox"], height=height, width=width, apply_boundary=True),
                    strict=False,
                )
            ),
            "confidence": face["det_score"],
            "landmarks": dict(
                zip(
                    FaceLandmarks5.model_fields.keys(),
                    normalize(face["kps"].flatten(), height=height, width=width),
                    strict=False,
                )
            ),
            "embedding": normalize_embedding(face["embedding"]),
        }
        if self.get_pose:
            annotation["pose"] = {
                "pitch": math.degrees(math.asin(math.sin(math.radians(face["pose"][0])))),
                "yaw": -math.degrees(math.asin(math.sin(math.radians(face["pose"][1])))),
                "roll": math.degrees(math.asin(math.sin(math.radians(face["pose"][2])))),
            }
        if self.get_age_and_sex:
            annotation["age"] = face["age"]
            annotation["sex"] = {0: Sex.FEMALE, 1: Sex.MALE}[face["gender"]]
        return annotation

    def _get(self, bgr: np.ndarray, det_size: int | None) -> list[Face]:
        """`FaceAnalysis.get` with an optional detector input size for this call only.

        On CPU every face of the image is embedded in one recognition call (~24% faster on group photos).
        On a GPU InsightFace's own per-face calls are faster: onnxruntime re-plans its memory whenever the
        batch size changes, which costs more there than the calls saved.
        """
        if det_size is None and not self._batch_recognition:
            return self.model.get(bgr)
        bboxes, kpss = self.model.det_model.detect(
            bgr, input_size=(det_size, det_size) if det_size else None, max_num=0, metric="default"
        )
        faces = [
            Face(bbox=bboxes[i, 0:4], kps=None if kpss is None else kpss[i], det_score=bboxes[i, 4])
            for i in range(bboxes.shape[0])
        ]
        for task, model in self.model.models.items():
            if task == "detection" or (task == "recognition" and self._batch_recognition):
                continue
            for face in faces:
                model.get(bgr, face)
        recognition = self.model.models.get("recognition")
        if self._batch_recognition and faces and recognition is not None:
            size = recognition.input_size[0]
            crops = [face_align.norm_crop(bgr, landmark=face.kps, image_size=size) for face in faces]
            for face, embedding in zip(faces, recognition.get_feat(crops), strict=True):
                face.embedding = embedding.flatten()
        return faces

    def infer(
        self,
        img: Image.Image,
        min_conf: float = 0.3,
        min_size: int = 30,
        det_size: int | None = None,
    ) -> list[FaceAnnotation]:
        """Infer faces from an image.

        Args:
            img (Image.Image): Image to infer faces from.
            min_conf (float, optional): Minimum confidence to consider a face. Defaults to 0.3.
            min_size (int, optional): Minimum size both dimensions of a face must be for an embedding to be associated. Defaults to 30.
            det_size (int | None, optional): Detector input side for this call; the model's own when None.
        """
        rgb = np.array(img.convert("RGB"))
        height, width = rgb.shape[:2]
        # BGR for the model, copied contiguous once: a reversed-channel view made OpenCV copy the whole
        # image again for every face it aligned (2.3x slower on a GPU for group photos)
        faces = self._get(np.ascontiguousarray(rgb[..., ::-1]), det_size)
        faces = [self.standardize(f, height=height, width=width) for f in faces]
        faces = [f for f in faces if not is_face_backwards(f) and f["confidence"] >= min_conf]
        for face in faces:
            face["quality"] = face_quality(
                image=rgb, bbox=face["bbox"], landmarks=face["landmarks"], confidence=face["confidence"]
            )
        return faces

    def find_portrait(self, img: Image.Image, min_conf: float = 0.5) -> list[FaceAnnotation]:
        """Faces on an identity document photo, trying it turned and at a larger detector size.

        A card photographed sideways or small in a large photo is often missed by plain detection.
        The first attempt that finds a face wins; boxes and landmarks are mapped back onto `img` as given.
        """
        for angle, det_size in PORTRAIT_ATTEMPTS:
            turned = img.rotate(angle, expand=True) if angle else img
            faces = self.infer(turned, min_conf=min_conf, det_size=det_size)
            if faces:
                return [unrotate(face, angle=angle) for face in faces]
        return []
