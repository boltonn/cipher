"""The wrapper (retrieval adapter merged in) against Jina's own `encode` on the unmerged adapter model."""

from pathlib import Path

import numpy as np
import pytest
import torch
from clir.models.pytorch import TextEmbeddingPytorchModel
from transformers import AutoModel

MODEL_DIR = Path.home() / "models" / "transformers" / "jina-embeddings-v5-text-small"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
TEXTS = [
    "Overview of climate change impacts on coastal cities",
    "Greg Wexley approved the Rotterdam shipment budget on Friday",
    "Quarterly pipeline review: delivery estimates for the northern warehouse",
]

pytestmark = pytest.mark.skipif(not MODEL_DIR.is_dir(), reason=f"model not downloaded to {MODEL_DIR}")


@pytest.fixture(scope="module")
def wrapper() -> TextEmbeddingPytorchModel:
    return TextEmbeddingPytorchModel(model_dir=MODEL_DIR, device=DEVICE)


@pytest.fixture(scope="module")
def reference() -> torch.nn.Module:
    return AutoModel.from_pretrained(MODEL_DIR, local_files_only=True, trust_remote_code=True).to(DEVICE)


@pytest.mark.parametrize("is_query", [True, False])
def test_matches_reference_encode(
    wrapper: TextEmbeddingPytorchModel, reference: torch.nn.Module, is_query: bool
) -> None:
    ours = wrapper.encode(TEXTS, task="retrieval", is_query=is_query)
    theirs = reference.encode(texts=TEXTS, task="retrieval", prompt_name="query" if is_query else "document")
    theirs = torch.nn.functional.normalize(theirs.float(), dim=-1).cpu().numpy()

    assert wrapper.merged_task == "retrieval"
    np.testing.assert_allclose(np.linalg.norm(ours, axis=1), 1.0, atol=1e-5)
    assert (ours * theirs).sum(axis=1).min() > 0.995


def test_other_tasks_refused(wrapper: TextEmbeddingPytorchModel) -> None:
    with pytest.raises(ValueError, match="only 'retrieval'"):
        wrapper.encode(["x"], task="clustering")
