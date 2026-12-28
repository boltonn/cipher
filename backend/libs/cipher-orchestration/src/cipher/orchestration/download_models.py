"""Fetch the models Cipher runs on into `MODEL_DIR`, several at once. Re-running fetches only what is missing."""

import hashlib
import shutil
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.utils import filter_repo_objects

from cipher.utils.models import ModelFile

_CHUNK = 1 << 20
_WEIGHTS = (".safetensors", ".onnx")
_GITHUB = "https://github.com"
_PLATE_OCR = f"{_GITHUB}/ankandrew/fast-plate-ocr/releases/download/arg-plates"


@dataclass(frozen=True)
class HubModel:
    """A Hugging Face repository, less the copies of its weights in formats Cipher doesn't read."""

    repo: str
    revision: str | None = None
    ignore: tuple[str, ...] = ("*.bin", "*.h5", "*.msgpack", "onnx/*", "openvino/*")

    def fetch(self, target: Path) -> None:
        """Download into `target`; finished files are kept and partial ones resumed."""
        # not `snapshot_download`: two of those at once break each other's progress bars
        info = HfApi().model_info(self.repo, revision=self.revision)
        files = [file.rfilename for file in info.siblings or []]
        wanted = list(filter_repo_objects(files, ignore_patterns=list(self.ignore)))
        if not any(name.endswith(_WEIGHTS) for name in wanted):
            raise RuntimeError(f"{self.repo} has no weights in a format Cipher reads")
        for name in wanted:
            hf_hub_download(self.repo, name, revision=info.sha, local_dir=target)


@dataclass(frozen=True)
class WebFile:
    """One file, checked against its sha256; a zip is unpacked into `unpack_to` below the model's folder."""

    url: str
    sha256: str
    unpack_to: str | None = None

    def fetch(self, target: Path) -> None:
        """Download to `target` unless it is there; it only appears there once complete and verified."""
        done = target / self.unpack_to if self.unpack_to else target
        if done.exists():
            return
        done.parent.mkdir(parents=True, exist_ok=True)
        partial = done.with_name(f"{done.name}.part")
        self._download(partial)
        if self.unpack_to is None:
            partial.replace(done)
            return
        unpacked = done.with_name(f"{done.name}.unpacking")
        shutil.rmtree(unpacked, ignore_errors=True)
        with zipfile.ZipFile(partial) as archive:
            archive.extractall(unpacked)
        unpacked.replace(done)
        partial.unlink()

    def _download(self, partial: Path) -> None:
        have = partial.stat().st_size if partial.exists() else 0
        request = urllib.request.Request(self.url, headers={"Range": f"bytes={have}-"} if have else {})
        with urllib.request.urlopen(request, timeout=60) as response:
            is_resumed = response.status == 206
            with partial.open("ab" if is_resumed else "wb") as handle:
                shutil.copyfileobj(response, handle, _CHUNK)
        with partial.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != self.sha256:
            partial.unlink()
            raise RuntimeError(f"{self.url} doesn't match its checksum; nothing was kept")


@dataclass(frozen=True)
class WebFolder:
    """Several files kept in one folder, each under its own name."""

    files: tuple[WebFile, ...]

    def fetch(self, target: Path) -> None:
        """Download the ones not in `target` yet."""
        for file in self.files:
            file.fetch(target / file.url.rsplit("/", 1)[-1])


SOURCES: dict[ModelFile, HubModel | WebFile | WebFolder] = {
    ModelFile.TEXT_EMBEDDING: HubModel("jinaai/jina-embeddings-v5-text-small"),
    ModelFile.IMAGE_EMBEDDING: HubModel(
        # the safetensors conversion, never merged into the repository's main branch; same weights as its .bin
        "openai/clip-vit-base-patch16",
        revision="d815394a77ca2fa40f758cdda91e237c710bacfe",
    ),
    ModelFile.NERD: HubModel("nazgul44/nerd-canon-v3"),
    ModelFile.GLINER: HubModel("fastino/gliner2.5-multi-v1"),
    ModelFile.INDRA_OCR: HubModel("datalab-to/indra-ocr", revision="v1.1.0", ignore=()),
    ModelFile.LLM: HubModel("google/gemma-4-E4B-it"),
    ModelFile.FACE: WebFile(
        url=f"{_GITHUB}/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip",
        sha256="80ffe37d8a5940d59a7384c201a2a38d4741f2f3c51eef46ebb28218a7b0ca2f",
        unpack_to="models/buffalo_l",
    ),
    ModelFile.LANGUAGE: WebFile(
        url="https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.bin",
        sha256="7e69ec5451bc261cc7844e49e4792a85d7f09c06789ec800fc4a44aec362764e",
    ),
    ModelFile.PLATES: WebFolder(
        (
            WebFile(
                url=f"{_GITHUB}/ultralytics/assets/releases/download/v8.4.0/yolo26s.pt",
                sha256="646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b",
            ),
            WebFile(
                url=f"{_GITHUB}/ankandrew/open-image-models/releases/download/assets/yolo-v9-t-384-license-plates-end2end.onnx",
                sha256="888397b96d761c89db40bc9c305838e8652660f5e282c2cadebbe8d2951a77a8",
            ),
            WebFile(
                url=f"{_PLATE_OCR}/cct_s_v2_global.onnx",
                sha256="384bbbd2cea3ef54761d3df70822ef3a349ee1a112aeafddbe0e3ba06bc6e47b",
            ),
            WebFile(
                url=f"{_PLATE_OCR}/cct_s_v2_global_plate_config.yaml",
                sha256="0335c74a305173bb6f393efed0fde03cadeaa0b649ed8e19f431016d8232d0a6",
            ),
        )
    ),
}


def download_models(
    root: Path, *, models: list[ModelFile], on_done: Callable[[ModelFile, Exception | None], None]
) -> bool:
    """Fetch `models` into `root` at the same time; one failing doesn't stop the others.

    Args:
        root: The folder holding every model.
        models: Which of `SOURCES`.
        on_done: Called as each finishes, with what went wrong if it failed.

    Returns:
        Whether every one is there.
    """
    is_complete = True
    with ThreadPoolExecutor(max_workers=len(models) or 1) as pool:
        running = {pool.submit(SOURCES[model].fetch, root / model.value): model for model in models}
        for finished in as_completed(running):
            error = finished.exception()
            if error is not None and not isinstance(error, Exception):
                raise error
            is_complete = is_complete and error is None
            on_done(running[finished], error)
    return is_complete
