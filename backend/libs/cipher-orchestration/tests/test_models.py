"""Finding models in `MODEL_DIR`, and downloading them (local files stand in for the web)."""

import hashlib
import zipfile

import pytest

from cipher.orchestration.download_models import SOURCES, WebFile, WebFolder, download_models
from cipher.utils.models import ModelFile, model_path, required_model_path


def _served(path, **options) -> WebFile:
    return WebFile(url=path.as_uri(), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), **options)


def test_a_model_is_found_only_where_model_dir_holds_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # away from the .env here
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    (tmp_path / "insightface").mkdir()
    assert model_path(ModelFile.FACE) == tmp_path / "insightface"
    assert model_path(ModelFile.LANGUAGE) is None
    with pytest.raises(ValueError, match="cipher download-models"):
        required_model_path(ModelFile.LANGUAGE)
    monkeypatch.setenv("MODEL_DIR", "")
    assert model_path(ModelFile.FACE) is None


def test_files_are_fetched_checked_and_unpacked(tmp_path, monkeypatch):
    source, root = tmp_path / "model.bin", tmp_path / "models"
    source.write_bytes(b"weights")
    archive = tmp_path / "faces.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("det.onnx", "x")
    monkeypatch.setitem(SOURCES, ModelFile.LANGUAGE, _served(source))
    monkeypatch.setitem(SOURCES, ModelFile.FACE, _served(archive, unpack_to="models/buffalo_l"))
    monkeypatch.setitem(SOURCES, ModelFile.PLATES, WebFolder((WebFile(url=source.as_uri(), sha256="wrong"),)))
    failed = {}
    models = [ModelFile.LANGUAGE, ModelFile.FACE, ModelFile.PLATES]
    assert not download_models(root, models=models, on_done=lambda model, error: failed.update({model: error}))
    assert (root / "fasttext/lid.176.bin").read_bytes() == b"weights"
    assert (root / "insightface/models/buffalo_l/det.onnx").is_file()
    assert "checksum" in str(failed[ModelFile.PLATES])
    assert not list(root.rglob("*.part")) and not list((root / "plates").iterdir())

    source.unlink()  # already there: not fetched again
    assert download_models(root, models=[ModelFile.LANGUAGE], on_done=lambda model, error: None)


def test_every_model_but_the_locally_trained_ones_has_a_source():
    assert set(ModelFile) - set(SOURCES) == {ModelFile.IMAGE_HEADS, ModelFile.EASYOCR}
