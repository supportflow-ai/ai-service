import hashlib
import io
import json
import tarfile

import pytest

from scripts.download_ml_artifact import download_and_verify


def _fixture(tmp_path, *, manifest_override=None, archive_override=None):
    model = b"deterministic-model-bytes"
    folds = b'{"folds": []}'
    manifest = {
        "schemaVersion": 2,
        "name": "tfidf-lr",
        "version": "v1.1.0",
        "status": "candidate",
        "sourceSha": "a" * 40,
        "dataset": {"version": "ci-fixture-v1", "sha256": "b" * 64},
        "files": {
            "model.joblib": hashlib.sha256(model).hexdigest(),
            "folds.json": hashlib.sha256(folds).hexdigest(),
        },
    }
    if manifest_override:
        manifest.update(manifest_override)

    archive_buffer = io.BytesIO()
    with tarfile.open(fileobj=archive_buffer, mode="w:gz") as archive:
        for name, data in (
            ("model.joblib", model),
            ("folds.json", folds),
            ("manifest.json", json.dumps(manifest).encode()),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    archive = archive_override if archive_override is not None else archive_buffer.getvalue()

    lock = {
        "repository": "supportflow-ai/ai-service",
        "releaseTag": "model-v1.1.0",
        "assetName": "ml-e1-v1.1.0.tar.gz",
        "sha256": hashlib.sha256(archive).hexdigest(),
        "sizeBytes": len(archive),
        "modelName": "tfidf-lr",
        "modelVersion": "v1.1.0",
        "status": "candidate",
        "sourceSha": "a" * 40,
        "manifestFiles": manifest["files"],
    }
    lock_path = tmp_path / "lock.json"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    archive_path = tmp_path / "artifact.tar.gz"
    archive_path.write_bytes(archive)
    return lock_path, archive_path, tmp_path / "out"


def test_download_verifies_and_reports_pinned_model_provenance(tmp_path):
    lock, archive, output = _fixture(tmp_path)
    result = download_and_verify(lock, output, local_archive=archive)
    assert result["modelVersion"] == "tfidf-lr@v1.1.0"
    assert result["status"] == "candidate"
    assert result["artifactSourceSha"] == "a" * 40
    assert result["datasetVersion"] == "ci-fixture-v1"
    assert result["datasetSha256"] == "b" * 64
    assert result["filesVerified"] == ["folds.json", "model.joblib"]


@pytest.mark.parametrize(
    "override",
    [
        {"name": "different-model"},
        {"version": "v9.9.9"},
        {"status": "approved"},
        {"sourceSha": "not-a-git-sha"},
        {"sourceSha": "d" * 40},
        {"dataset": {"version": "", "sha256": "b" * 64}},
        {"dataset": {"version": "dataset-v1", "sha256": "not-a-sha"}},
    ],
)
def test_manifest_metadata_mismatch_fails_closed(tmp_path, override):
    lock, archive, output = _fixture(tmp_path, manifest_override=override)
    with pytest.raises(RuntimeError):
        download_and_verify(lock, output, local_archive=archive)


def test_archive_size_mismatch_fails_closed(tmp_path):
    lock, archive, output = _fixture(tmp_path)
    data = json.loads(lock.read_text())
    data["sizeBytes"] += 1
    lock.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RuntimeError, match="Kích thước artifact"):
        download_and_verify(lock, output, local_archive=archive)


def test_manifest_file_hash_mismatch_fails_closed(tmp_path):
    lock, archive, output = _fixture(tmp_path)
    data = json.loads(lock.read_text())
    data["manifestFiles"]["model.joblib"] = "0" * 64
    lock.write_text(json.dumps(data), encoding="utf-8")
    # Lock is intentionally changed without changing the archive digest.
    with pytest.raises(RuntimeError, match="Danh sách checksum"):
        download_and_verify(lock, output, local_archive=archive)


def test_archive_digest_mismatch_fails_closed(tmp_path):
    lock, archive, output = _fixture(tmp_path)
    archive.write_bytes(archive.read_bytes() + b"tampered")
    with pytest.raises(RuntimeError, match="SHA-256"):
        download_and_verify(lock, output, local_archive=archive)
