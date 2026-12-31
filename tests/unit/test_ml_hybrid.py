"""Kiểm thử toàn diện cho Hybrid E3b-Cal (artifact, provider, fallback, wiring, trainer)."""

from __future__ import annotations

import hashlib
import io
import json
import logging
from pathlib import Path

import joblib
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sklearn.linear_model import LogisticRegression

from scripts.download_ml_artifact import _verify_lock_and_manifest
from supportflow_ai.adapters.classifiers.ml.artifact import (
    ArtifactError,
    load_manifest,
)
from supportflow_ai.adapters.classifiers.ml.provider import (
    MODEL_FILE,
    MlClassifier,
    _embed_for_hybrid,
)
from supportflow_ai.adapters.markdown_chunker import DeterministicMarkdownChunker
from supportflow_ai.application.embedding.index import PrepareKnowledgeIndex
from supportflow_ai.config import Settings
from supportflow_ai.domain.classification import SuggestionField
from supportflow_ai.domain.knowledge import PROFILE
from supportflow_ai.main import create_app
from supportflow_ai.observability.logging import JsonFormatter
from tests.unit.ml_artifact_helper import (
    TRAINING_PAIRS,
    build_model_bytes,
    capture_logs,
    manifest_for,
    save_manifest,
    write_artifact,
)
from tests.unit.test_train_classifier import SHA, standard_dataset
from training.classifier.train_hybrid import E5_HEAD_FILE, train_hybrid_classifier

PROVIDER_LOGGER = "supportflow_ai.adapters.classifiers.ml.provider"
DIM = 8


class DeterministicFakeEmbedder:
    """Embedder giả định tất định, không dùng PyTorch, mô phỏng đầy đủ giao diện LocalE5Embedder."""

    ready = True
    model_name = PROFILE.model
    model_revision = PROFILE.model_revision
    dimension = DIM

    def __init__(self) -> None:
        self.calls: list[str] = []

    def _vec(self, text: str) -> list[float]:
        low = text.lower()
        vec = np.full(self.dimension, 0.05, dtype=np.float64)
        if any(tok in low for tok in ("vpn", "anyconnect", "tu xa", "từ xa", "noi bo", "nội bộ")):
            vec[0] = 1.0
        if any(tok in low for tok in ("in", "giay", "giấy", "muc", "mực")):
            vec[1] = 1.0
        acc_tokens = ("mat khau", "mật khẩu", "tai khoan", "tài khoản", "khoa", "khóa")
        if any(tok in low for tok in acc_tokens):
            vec[2] = 1.0
        norm = float(np.linalg.norm(vec))
        return (vec / norm).tolist()

    def embed_one(self, text: str, *, timeout_s: float | None = None) -> list[float]:
        self.calls.append(text)
        return self._vec(text)

    def embed_many(self, texts):
        return [self.embed_one(text) for text in texts]


class _SimpleTokenizer:
    def offsets(self, text: str):
        return [(i, i + 1) for i in range(len(text))]

    def count(self, text: str) -> int:
        return len(text) + 2


def _build_e5_head_bytes(embedder: DeterministicFakeEmbedder):
    # Dùng 4 mẫu mỗi lớp để CalibratedClassifierCV(cv=2) học ranh giới rõ giữa 3 lớp.
    pairs = TRAINING_PAIRS * 2
    x = np.asarray([embedder.embed_one(f"passage: {text}") for text, _ in pairs])
    y = [label for _, label in pairs]
    clf = LogisticRegression(C=10.0, max_iter=1000, random_state=0)
    clf.fit(x, y)
    buf = io.BytesIO()
    joblib.dump(clf, buf)
    return buf.getvalue()


def _write_hybrid_artifact(
    model_dir: Path,
    embedder: DeterministicFakeEmbedder,
    *,
    status: str = "candidate",
    calibrated: bool = True,
    blend_method: str = "linear",
    threshold: float = 0.2,
    fallback_threshold: float = 0.2,
    hybrid_overrides: dict | None = None,
) -> dict:
    model_bytes = build_model_bytes(calibrated=calibrated)
    head_bytes = _build_e5_head_bytes(embedder)
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / MODEL_FILE).write_bytes(model_bytes)
    (model_dir / E5_HEAD_FILE).write_bytes(head_bytes)
    manifest = manifest_for(model_bytes, status=status, calibrated=calibrated)
    manifest["thresholds"] = {"category": threshold}
    manifest["files"][E5_HEAD_FILE] = hashlib.sha256(head_bytes).hexdigest()
    hybrid_block = {
        "headFile": E5_HEAD_FILE,
        "embeddingModel": embedder.model_name,
        "embeddingRevision": embedder.model_revision,
        "embeddingDimension": embedder.dimension,
        "textPrefix": "passage: ",
        "blendMethod": blend_method,
        "tfidfWeight": 0.6,
        "temperature": 0.55,
        "fallbackThreshold": fallback_threshold,
    }
    if hybrid_overrides:
        hybrid_block.update(hybrid_overrides)
    manifest["hybrid"] = hybrid_block
    save_manifest(model_dir, manifest)
    return manifest


def _make_ml(model_dir: Path, *, embedder=None, allow_dev_stub: bool = False) -> MlClassifier:
    return MlClassifier(
        model_dir=str(model_dir),
        allow_dev_stub=allow_dev_stub,
        max_concurrency=1,
        max_queue=0,
        queue_timeout_s=2.0,
        embedder=embedder,
    )


def test_hybrid_manifest_loads_and_exposes_config(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder)
    manifest = load_manifest(tmp_path)
    assert manifest.hybrid is not None
    assert manifest.hybrid.head_file == E5_HEAD_FILE
    assert manifest.hybrid.blend_method == "linear"
    assert manifest.hybrid.tfidf_weight == pytest.approx(0.6)
    assert manifest.hybrid.temperature == pytest.approx(0.55)
    assert manifest.hybrid.embedding_dimension == DIM


@pytest.mark.parametrize(
    "override",
    [
        {"headFile": "missing.joblib"},
        {"headFile": MODEL_FILE},
        {"blendMethod": "harmonic"},
        {"tfidfWeight": 0.0},
        {"tfidfWeight": 1.0},
        {"tfidfWeight": True},
        {"temperature": 0.01},
        {"temperature": 20.0},
        {"fallbackThreshold": -0.1},
        {"fallbackThreshold": 1.1},
        {"embeddingDimension": 0},
        {"embeddingDimension": True},
        {"embeddingModel": ""},
        {"extra": 1},
    ],
)
def test_malformed_hybrid_manifest_is_refused(tmp_path, override):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, hybrid_overrides=override)
    with pytest.raises(ArtifactError) as raised:
        load_manifest(tmp_path)
    assert raised.value.code == "artifact_hybrid_invalid"


def test_tampered_e5_head_is_refused(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder)
    (tmp_path / E5_HEAD_FILE).write_bytes(b"tampered-head")
    with pytest.raises(ArtifactError) as raised:
        load_manifest(tmp_path)
    assert raised.value.code == "artifact_sha_mismatch"


@pytest.mark.parametrize("blend_method", ["linear", "logpool"])
async def test_hybrid_classifier_uses_embedder_and_blends_probabilities(tmp_path, blend_method):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, blend_method=blend_method)
    embedder.calls.clear()
    classifier = _make_ml(tmp_path, embedder=embedder)
    try:
        assert classifier.ready
        assert classifier.hybrid_active
        # Câu không trùng từ khóa VPN trực tiếp, nhưng ngữ nghĩa có "từ xa / nội bộ"
        pred = await classifier.classify(
            title="Làm việc từ xa không vào được hệ thống nội bộ", description="",
        )
    finally:
        classifier.close()
    assert len(embedder.calls) == 1
    assert embedder.calls[0].startswith("passage: ")
    (suggestion,) = pred.suggestions
    assert suggestion.field is SuggestionField.CATEGORY
    assert suggestion.value == "VPN"
    assert suggestion.score is not None and 0.0 <= suggestion.score <= 1.0


async def test_hybrid_falls_back_to_tfidf_when_embedder_absent(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, threshold=0.99, fallback_threshold=0.0)
    expected_proba = joblib.load(tmp_path / MODEL_FILE).predict_proba(
        ["vpn không kết nối được\nvpn khong ket noi duoc"],
    )[0]
    classifier = _make_ml(tmp_path, embedder=None)
    try:
        assert classifier.ready
        assert not classifier.hybrid_active
        # Dù threshold hybrid=0.99, chế độ fallback dùng fallbackThreshold=0.0 nên vẫn trả gợi ý.
        pred = await classifier.classify(title="vpn không kết nối được", description="")
    finally:
        classifier.close()
    assert pred.suggestions[0].value.value in {"VPN", "PRINT", "ACC"}
    assert pred.suggestions[0].score == pytest.approx(float(expected_proba.max()))


async def test_hybrid_ignores_mismatched_embedder_and_falls_back(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, threshold=0.99, fallback_threshold=0.0)

    class WrongRevisionEmbedder(DeterministicFakeEmbedder):
        model_revision = "0" * 40

    with capture_logs(PROVIDER_LOGGER) as logs:
        classifier = _make_ml(tmp_path, embedder=WrongRevisionEmbedder())
    try:
        assert classifier.ready
        assert not classifier.hybrid_active
        assert any("embedding_revision_mismatch" in msg for msg in logs.messages())
        pred = await classifier.classify(title="vpn không kết nối được", description="")
    finally:
        classifier.close()
    assert pred.suggestions[0].value.value in {"VPN", "PRINT", "ACC"}


async def test_hybrid_falls_back_cleanly_when_embedder_busy_without_logging_ticket(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, threshold=0.99, fallback_threshold=0.0)
    secret_ticket = "bi-mat-khong-duoc-ghi-log-12345"

    class BusyEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            raise TimeoutError("embedder_busy")

    classifier = _make_ml(tmp_path, embedder=BusyEmbedder())
    try:
        with capture_logs(PROVIDER_LOGGER) as logs:
            pred = await classifier.classify(
                title=f"vpn không kết nối được {secret_ticket}", description="",
            )
    finally:
        classifier.close()
    assert pred.suggestions[0].value.value in {"VPN", "PRINT", "ACC"}
    assert any("ml_hybrid_fallback reason=embedder_busy" in msg for msg in logs.messages())
    assert secret_ticket not in logs.text()


def test_create_app_attaches_shared_embedder_to_ml_classifier(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder)
    preparer = PrepareKnowledgeIndex(DeterministicMarkdownChunker(_SimpleTokenizer()), embedder)
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
        index_preparer=preparer,
    )
    with TestClient(app) as client:
        assert app.state.classifier.ready
        assert app.state.classifier.hybrid_active
        assert app.state.classifier._embedder is embedder
        assert client.get("/health/ready").status_code == 200


async def test_train_hybrid_produces_verified_artifact_compatible_with_lock_and_provider(tmp_path):
    embedder = DeterministicFakeEmbedder()
    dataset = standard_dataset(tmp_path / "data", approvalAI06="AI-06-APPROVED-TEST")
    out = tmp_path / "hybrid-out"

    manifest = train_hybrid_classifier(
        dataset,
        out,
        source_sha=SHA,
        embedder=embedder,
        status="candidate",
        name="tfidf-e5-hybrid",
        artifact_version="v1.2.0-test",
        cost_wrong=3.0,
        cost_triage=1.0,
    )
    assert manifest["schemaVersion"] == 2
    assert manifest["hybrid"]["headFile"] == E5_HEAD_FILE
    assert set(manifest["files"]) == {MODEL_FILE, E5_HEAD_FILE, "folds.json"}

    # Kiểm tương thích trực tiếp với kiểm tra provenance của scripts/download_ml_artifact.py
    lock = {
        "repository": "supportflow-ai/ai-service",
        "releaseTag": "model-v1.2.0-test",
        "assetName": "ml-hybrid-v1.2.0-test.tar.gz",
        "sha256": "b" * 64,
        "sizeBytes": 1234,
        "modelName": manifest["name"],
        "modelVersion": manifest["version"],
        "status": manifest["status"],
        "sourceSha": SHA,
        "manifestFiles": manifest["files"],
    }
    _verify_lock_and_manifest(lock, manifest)

    # Nạp vào MlClassifier thật (cả có embedder lẫn fallback không embedder)
    clf_hybrid = _make_ml(out, embedder=embedder)
    clf_fallback = _make_ml(out, embedder=None)
    try:
        assert clf_hybrid.ready and clf_hybrid.hybrid_active
        assert clf_fallback.ready and not clf_fallback.hybrid_active
        pred = await clf_hybrid.classify(title="vpn không kết nối được", description="")
        assert pred.suggestions[0].value == "VPN"
        assert pred.suggestions[0].score is not None
        pred_fb = await clf_fallback.classify(title="vpn không kết nối được", description="")
        assert pred_fb.suggestions[0].value == "VPN"
    finally:
        clf_hybrid.close()
        clf_fallback.close()


def test_non_hybrid_artifact_still_loads_with_embedder_attached(tmp_path):
    write_artifact(tmp_path, status="candidate", calibrated=True)
    classifier = _make_ml(tmp_path, embedder=DeterministicFakeEmbedder())
    try:
        assert classifier.ready
        assert not classifier.hybrid_active
    finally:
        classifier.close()


class _JsonLogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(JsonFormatter().format(record))


def _post_and_capture_completed_log(app, *, title: str, description: str) -> tuple[dict, str]:
    payload = {
        "requestId": "00000000-0000-0000-0000-000000000001",
        "ticketId": "00000000-0000-0000-0000-000000000002",
        "ticketRevision": 1,
        "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
        "title": title,
        "description": description,
    }
    handler = _JsonLogCapture()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        with TestClient(app) as client:
            response = client.post("/v1/ticket-classifications", json=payload)
    finally:
        root.removeHandler(handler)
    assert response.status_code == 200
    body = response.json()
    assert "hybrid_active" not in body
    assert "hybridActive" not in body
    all_text = "\n".join(handler.lines)
    parsed = [json.loads(line) for line in handler.lines]
    completed = next(entry for entry in parsed if entry["message"] == "classification_completed")
    return completed, all_text


def test_completed_log_reports_hybrid_active_true_when_hybrid_runs(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder)
    preparer = PrepareKnowledgeIndex(DeterministicMarkdownChunker(_SimpleTokenizer()), embedder)
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
        index_preparer=preparer,
    )
    marker = "NOI-DUNG-MAT-HYBRID-OK-9911"
    entry, raw_logs = _post_and_capture_completed_log(
        app, title=f"vpn không kết nối được {marker}", description=marker,
    )
    assert entry["provider"] == "ml"
    assert entry["hybrid_active"] is True
    assert marker not in raw_logs


def test_completed_log_reports_hybrid_active_false_without_embedder(tmp_path):
    embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, embedder, threshold=0.99, fallback_threshold=0.0)
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
    )
    marker = "NOI-DUNG-MAT-NO-EMB-9912"
    entry, raw_logs = _post_and_capture_completed_log(
        app, title=f"vpn không kết nối được {marker}", description=marker,
    )
    assert entry["provider"] == "ml"
    assert entry["hybrid_active"] is False
    assert marker not in raw_logs


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: TimeoutError("embedder_busy"),
        lambda: RuntimeError("secret-provider-error-detail"),
    ],
)
def test_completed_log_reports_hybrid_active_false_when_embedder_falls_back(tmp_path, exc_factory):
    base_embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, base_embedder, threshold=0.99, fallback_threshold=0.0)

    class FailingEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            raise exc_factory()

    failing = FailingEmbedder()
    preparer = PrepareKnowledgeIndex(DeterministicMarkdownChunker(_SimpleTokenizer()), failing)
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
        index_preparer=preparer,
    )
    # Trước request cờ tĩnh vẫn là True; log của request fallback BẮT BUỘC là False.
    assert app.state.classifier.hybrid_active is True
    marker = "NOI-DUNG-MAT-FALLBACK-9913"
    entry, raw_logs = _post_and_capture_completed_log(
        app, title=f"vpn không kết nối được {marker}", description=marker,
    )
    assert entry["provider"] == "ml"
    assert entry["hybrid_active"] is False
    assert marker not in raw_logs
    assert "secret-provider-error-detail" not in raw_logs


def test_completed_log_tracks_hybrid_active_per_request_without_cross_talk(tmp_path):
    base_embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, base_embedder, threshold=0.99, fallback_threshold=0.0)
    state = {"fail": False}

    class FlakyEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            if state["fail"]:
                raise TimeoutError("embedder_busy")
            return super().embed_one(text, timeout_s=timeout_s)

    flaky = FlakyEmbedder()
    preparer = PrepareKnowledgeIndex(DeterministicMarkdownChunker(_SimpleTokenizer()), flaky)
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
        index_preparer=preparer,
    )
    def _post_with_client(client, *, title: str, description: str) -> dict:
        payload = {
            "requestId": "00000000-0000-0000-0000-000000000001",
            "ticketId": "00000000-0000-0000-0000-000000000002",
            "ticketRevision": 1,
            "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
            "title": title,
            "description": description,
        }
        handler = _JsonLogCapture()
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            response = client.post("/v1/ticket-classifications", json=payload)
        finally:
            root.removeHandler(handler)
        assert response.status_code == 200
        parsed = [json.loads(line) for line in handler.lines]
        return next(entry for entry in parsed if entry["message"] == "classification_completed")

    with TestClient(app) as client:
        state["fail"] = True
        fallback_entry = _post_with_client(
            client, title="vpn không kết nối được", description="máy tính mất kết nối vpn",
        )
        state["fail"] = False
        hybrid_entry = _post_with_client(
            client, title="vpn không kết nối được", description="máy tính mất kết nối vpn",
        )
    assert fallback_entry["hybrid_active"] is False
    assert hybrid_entry["hybrid_active"] is True


async def test_zero_vector_falls_back_to_tfidf_via_trace_and_http(tmp_path):
    base_embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, base_embedder, threshold=0.99, fallback_threshold=0.0)
    expected_proba = joblib.load(tmp_path / MODEL_FILE).predict_proba(
        ["vpn không kết nối được\nvpn khong ket noi duoc"],
    )[0]

    class ZeroVectorEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            return [0.0] * self.dimension

    zero_embedder = ZeroVectorEmbedder()
    classifier = _make_ml(tmp_path, embedder=zero_embedder)
    try:
        assert classifier.hybrid_active is True
        with capture_logs(PROVIDER_LOGGER) as logs:
            pred, hybrid_used = await classifier.classify_with_trace(
                title="vpn không kết nối được", description="",
            )
    finally:
        classifier.close()
    assert hybrid_used is False
    assert pred.suggestions[0].value.value in {"VPN", "PRINT", "ACC"}
    assert pred.suggestions[0].score == pytest.approx(float(expected_proba.max()))
    assert any("ml_hybrid_fallback reason=embedder_failed" in msg for msg in logs.messages())

    preparer = PrepareKnowledgeIndex(
        DeterministicMarkdownChunker(_SimpleTokenizer()), zero_embedder,
    )
    app = create_app(
        Settings(
            _env_file=None,
            auth_enabled=False,
            classifier_provider="ml",
            classifier_model_dir=str(tmp_path),
        ),
        index_preparer=preparer,
    )
    assert app.state.classifier.hybrid_active is True
    marker = "NOI-DUNG-MAT-ZERO-VEC-9914"
    entry, raw_logs = _post_and_capture_completed_log(
        app, title=f"vpn không kết nối được {marker}", description=marker,
    )
    assert entry["provider"] == "ml"
    assert entry["hybrid_active"] is False
    assert "ml_hybrid_fallback reason=embedder_failed" in raw_logs
    assert marker not in raw_logs


@pytest.mark.parametrize(
    "bad_vector",
    [
        [0.0] * DIM,
        [-0.0] * DIM,
        [float("nan")] * DIM,
        [float("inf")] * DIM,
        [1e308] * DIM,
        [True] * DIM,
        b"\x01" * DIM,
        [],
        [1.0] * (DIM - 1),
        [10**400] * DIM,
    ],
)
def test_embed_for_hybrid_rejects_zero_and_invalid_vectors(tmp_path, bad_vector):
    base_embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, base_embedder)
    hybrid = load_manifest(tmp_path).hybrid
    assert hybrid is not None

    class BadVectorEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            return bad_vector

    with pytest.raises(ValueError, match="invalid_embedding_vector"):
        _embed_for_hybrid(BadVectorEmbedder(), "vpn", hybrid, timeout_s=1.0)


def test_embed_for_hybrid_accepts_small_nonzero_vector_without_underflow(tmp_path):
    base_embedder = DeterministicFakeEmbedder()
    _write_hybrid_artifact(tmp_path, base_embedder)
    hybrid = load_manifest(tmp_path).hybrid
    assert hybrid is not None

    class TinyVectorEmbedder(DeterministicFakeEmbedder):
        def embed_one(self, text: str, *, timeout_s: float | None = None):
            return [1e-200] * DIM

    vector = _embed_for_hybrid(TinyVectorEmbedder(), "vpn", hybrid, timeout_s=1.0)
    assert len(vector) == DIM
    assert vector == [1e-200] * DIM
