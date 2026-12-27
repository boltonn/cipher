"""Which images later steps should read, judged from their CLIP embeddings with text prompts (zero-shot).

`embed-images` saves every image's score for each tag here, so what OCR, identity documents and emblems will read
can be counted before they run. Each of those steps scores the images again, with its own threshold.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from cipher.schemas.identity.emblem import EMBLEM_TAG
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, IDENTITY_DOCUMENT_TAG

if TYPE_CHECKING:
    from setfitcv.model import CLIP

CLIP_SOURCE_PREFIX = "clip:"

CLIP_TAGS: dict[str, tuple[str, ...]] = {
    HAS_TEXT_TAG: (
        "a screenshot",
        "a scanned document",
        "a photo of a document",
        "a receipt",
        "a handwritten note",
        "a sign with text",
        "a presentation slide",
        "a chart or diagram",
        "a map",
    ),
    IDENTITY_DOCUMENT_TAG: (
        "a photo of a passport data page",
        "a photo of an open passport with a portrait photo",
        "a scan of a passport",
        "a photo of a national identity card",
        "a photo of a driver's license",
        "a photo of a visa sticker in a passport",
        "a photo of a residence permit card",
    ),
    EMBLEM_TAG: (
        "a logo",
        "a company logo",
        "an emblem or crest",
        "a brand logo on a white background",
        "a seal or badge of an organization",
    ),
}
"""What an image with the tag looks like."""

CLIP_NEGATIVE_TAGS: dict[str, tuple[str, ...]] = {
    HAS_TEXT_TAG: (
        "a photo of a person",
        "a photo of a group of people",
        "a landscape photo",
        "a photo of an animal",
        "a photo of food",
        "a photo of a building",
        "a photo of an object",
    ),
    IDENTITY_DOCUMENT_TAG: (
        "a photo of a person",
        "a photo of a group of people",
        "a scan of a document page with text",
        "a screenshot",
        "a photo of a credit card",
        "a photo of a boarding pass",
        "a photo of a business card",
        "a photo of a receipt",
        "a photo of a landscape",
        "a photo of a building",
        "a logo",
        "a photo of a car",
    ),
    EMBLEM_TAG: (
        "a chart or graph",
        "a table of numbers",
        "a scanned page of text",
        "a photo of a person",
        "a photo",
        "a small icon",
        "a fragment of text",
        "a handwritten signature",
        "a map or diagram",
        "a blank strip",
    ),
}
"""What it could be mistaken for."""


@dataclass
class ClipTagFilter:
    """Zero-shot CLIP gate: keep an image when its probability mass on a tag's prompts clears `threshold`."""

    tag: str
    tag_embeddings: np.ndarray
    positive_count: int
    threshold: float
    model_name: str

    @classmethod
    def from_model(
        cls,
        model: "CLIP",
        *,
        tag: str,
        threshold: float = 0.5,
        prompts: list[str] | None = None,
        negative_prompts: list[str] | None = None,
    ) -> "ClipTagFilter":
        """Embed the tag's prompts once with the CLIP text tower.

        Args:
            model: The CLIP model that embedded the images; its name is recorded on the scores.
            tag: The tag to score, a key of `CLIP_TAGS`.
            threshold: Score an image needs to be kept.
            prompts: What an image with the tag looks like, instead of `CLIP_TAGS`.
            negative_prompts: What it could be mistaken for, instead of `CLIP_NEGATIVE_TAGS`.
        """
        positives = prompts or list(CLIP_TAGS[tag])
        negatives = negative_prompts or list(CLIP_NEGATIVE_TAGS[tag])
        input_ids = model.preprocess_txt([*positives, *negatives])["input_ids"]
        return cls(
            tag=tag,
            tag_embeddings=np.asarray(model.embed_txt_batch(input_ids), dtype=np.float32),
            positive_count=len(positives),
            threshold=threshold,
            model_name=f"{CLIP_SOURCE_PREFIX}{model.model_dir.name}",
        )

    def score(self, embedding: list[float]) -> float:
        """Softmax over all prompts (CLIP logit scale 100); the probability mass on the tag's own."""
        vector = np.asarray(embedding, dtype=np.float32)
        logits = 100.0 * self.tag_embeddings @ (vector / np.linalg.norm(vector))
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        return float(probabilities[: self.positive_count].sum())
