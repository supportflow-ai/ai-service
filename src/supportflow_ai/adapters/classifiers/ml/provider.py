"""Provider phân loại bằng mô hình sklearn nạp từ artifact (ml-classifier-plan.md mục 4, PR-4).

Chỉ phát gợi ý Category. Lỗi artifact hoặc môi trường làm `ready` = False: app vẫn khởi động,
`/health/ready` trả 503 và `classify` báo ProviderUnavailableError như NoOp. Lý do chỉ ghi vào log,
không ghi vào body. Gói này không import joblib hay scikit-learn ở mức module; chỉ import trong hàm.
"""

from __future__ import annotations

import io
import logging
import math
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import PackageNotFoundError, version
from numbers import Real
from typing import Any

from supportflow_ai.adapters.classifiers.ml.artifact import (
    ArtifactError,
    ArtifactManifest,
    HybridConfig,
    load_manifest,
    load_verified_bytes,
)
from supportflow_ai.adapters.classifiers.ml.contract_pin import CONTRACT_SHA256
from supportflow_ai.adapters.classifiers.ml.inference import BoundedInference
from supportflow_ai.adapters.classifiers.ml.text import (
    MODEL_INPUT_MAX_CHARS,
    compose_input,
    model_input,
    normalize,
)
from supportflow_ai.adapters.classifiers.severity_rules import infer_severity
from supportflow_ai.domain.classification import (
    Category,
    ClassificationPrediction,
    Suggestion,
    SuggestionField,
)
from supportflow_ai.domain.errors import ProviderUnavailableError
from supportflow_ai.ports.knowledge import BatchEmbedder

logger = logging.getLogger(__name__)

MODEL_FILE = "model.joblib"
_TAXONOMY = frozenset(item.value for item in Category)
_PACKAGES = (("scikit-learn", "sklearn"), ("numpy", "numpy"), ("joblib", "joblib"))
_DEFAULT_EMBEDDER_TIMEOUT_S = 1.0


class _NotReady(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class MlClassifier:
    def __init__(
        self,
        *,
        model_dir: str | None,
        allow_dev_stub: bool,
        max_concurrency: int,
        max_queue: int,
        queue_timeout_s: float,
        embedder: BatchEmbedder | None = None,
        embedder_timeout_s: float = _DEFAULT_EMBEDDER_TIMEOUT_S,
    ) -> None:
        self._runner = BoundedInference(
            max_concurrency=max_concurrency, max_queue=max_queue, queue_timeout_s=queue_timeout_s,
        )
        self._manifest: ArtifactManifest | None = None
        self._model: Any = None
        self._e5_head: Any = None
        self._embedder: BatchEmbedder | None = None
        self._embedder_timeout_s = embedder_timeout_s
        self._reason: str | None = None
        self._closed = False
        try:
            self._manifest, self._model, self._e5_head = _load(model_dir, allow_dev_stub)
        except ArtifactError as exc:
            self._reason = exc.code
        except _NotReady as exc:
            self._reason = exc.reason
        except Exception:
            # Pickle hoặc thư viện lỗi: không nạp, không ghi chi tiết (có thể chứa đường dẫn).
            self._reason = "model_load_failed"
        if self._reason is not None:
            logger.warning("ml_provider_not_ready reason=%s", self._reason)
        if embedder is not None:
            self.attach_embedder(embedder)

    def attach_embedder(self, embedder: BatchEmbedder | None) -> None:
        """Gắn embedder dùng chung (từ LocalE5Embedder của RAG) cho nhánh ngữ nghĩa E3b-Cal."""
        if embedder is None or self._manifest is None or self._manifest.hybrid is None:
            self._embedder = None
            return
        mismatch = _embedder_mismatch(embedder, self._manifest.hybrid)
        if mismatch is not None:
            logger.warning("ml_hybrid_embedder_ignored reason=%s", mismatch)
            self._embedder = None
            return
        self._embedder = embedder

    @property
    def hybrid_active(self) -> bool:
        return (
            self.ready
            and self._manifest is not None
            and self._manifest.hybrid is not None
            and self._e5_head is not None
            and self._embedder is not None
            and bool(getattr(self._embedder, "ready", False))
        )

    @property
    def name(self) -> str:
        return "ml"

    @property
    def ready(self) -> bool:
        return self._reason is None and not self._closed

    @property
    def model_version(self) -> str | None:
        return self._manifest.model_version if self.ready and self._manifest else None

    async def classify(self, *, title: str, description: str) -> ClassificationPrediction:
        prediction, _ = await self.classify_with_trace(title=title, description=description)
        return prediction

    async def classify_with_trace(
        self, *, title: str, description: str,
    ) -> tuple[ClassificationPrediction, bool]:
        if not self.ready or self._closed:
            raise ProviderUnavailableError("classification_provider_not_ready")
        text = model_input(title, description)
        semantic_base = compose_input(title, description, max_chars=MODEL_INPUT_MAX_CHARS)
        # Impact/Urgency theo rubric E0 (chỉ High), độc lập với model Category.
        severity = infer_severity(normalize(f"{title}\n{description}"))
        try:
            label, probability, threshold, hybrid_used = await self._runner.run(
                self._predict, text, semantic_base,
            )
        except ProviderUnavailableError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError("classification_inference_failed") from exc
        manifest = self._manifest
        if manifest is None:
            raise ProviderUnavailableError("classification_provider_not_ready")
        if probability < threshold:
            return ClassificationPrediction(suggestions=severity), hybrid_used
        # Dev-stub không bao giờ phát điểm; candidate chỉ phát điểm khi đã hiệu chỉnh.
        score = probability if manifest.calibrated and manifest.status == "candidate" else None
        suggestion = Suggestion(SuggestionField.CATEGORY, Category(label), score)
        return ClassificationPrediction(suggestions=(suggestion, *severity)), hybrid_used

    def close(self) -> None:
        self._closed = True
        self._runner.close()

    def _predict(self, text: str, semantic_base: str) -> tuple[str, float, float, bool]:
        manifest = self._manifest
        assert manifest is not None
        p_tfidf = self._model.predict_proba([text])[0]
        hybrid = manifest.hybrid
        if hybrid is None or self._e5_head is None:
            return (*self._top1(p_tfidf, manifest.thresholds["category"]), False)

        embedder = self._embedder
        if embedder is None or not getattr(embedder, "ready", False):
            return (*self._top1(p_tfidf, hybrid.fallback_threshold), False)

        try:
            vector = _embed_for_hybrid(
                embedder, semantic_base, hybrid, timeout_s=self._embedder_timeout_s,
            )
            p_e5_raw = self._e5_head.predict_proba([vector])[0]
            blended = _blend_and_scale(
                p_tfidf, self._model.classes_, p_e5_raw, self._e5_head.classes_, hybrid,
            )
        except TimeoutError:
            logger.warning("ml_hybrid_fallback reason=embedder_busy")
            return (*self._top1(p_tfidf, hybrid.fallback_threshold), False)
        except Exception:
            logger.warning("ml_hybrid_fallback reason=embedder_failed")
            return (*self._top1(p_tfidf, hybrid.fallback_threshold), False)

        return (*self._top1(blended, manifest.thresholds["category"]), True)

    def _top1(self, probabilities: Any, threshold: float) -> tuple[str, float, float]:
        index = int(probabilities.argmax())
        return str(self._model.classes_[index]), float(probabilities[index]), threshold


def _load(model_dir: str | None, allow_dev_stub: bool) -> tuple[ArtifactManifest, Any, Any]:
    if not model_dir:
        raise _NotReady("classifier_model_dir_missing")
    manifest = load_manifest(model_dir)
    if manifest.contract_sha256 != CONTRACT_SHA256:
        raise _NotReady("contract_sha_mismatch")
    if manifest.status == "dev-stub" and not allow_dev_stub:
        raise _NotReady("dev_stub_not_allowed")
    _check_environment(manifest.environment)
    data = load_verified_bytes(manifest, MODEL_FILE)
    # Import muộn: runtime không có joblib và scikit-learn (requirements-ml.txt).
    import joblib

    model = joblib.load(io.BytesIO(data))
    _check_model(model)

    e5_head: Any = None
    if manifest.hybrid is not None:
        head_data = load_verified_bytes(manifest, manifest.hybrid.head_file)
        e5_head = joblib.load(io.BytesIO(head_data))
        _check_model(e5_head)
        if {str(lbl) for lbl in e5_head.classes_} != {str(lbl) for lbl in model.classes_}:
            raise _NotReady("hybrid_classes_mismatch")
    return manifest, model, e5_head


def _embedder_mismatch(embedder: BatchEmbedder, hybrid: HybridConfig) -> str | None:
    model_name = getattr(embedder, "model_name", None)
    if model_name is not None and model_name != hybrid.embedding_model:
        return "embedding_model_mismatch"
    model_rev = getattr(embedder, "model_revision", None)
    if model_rev is not None and model_rev != hybrid.embedding_revision:
        return "embedding_revision_mismatch"
    dim = getattr(embedder, "dimension", None)
    if dim is not None and dim != hybrid.embedding_dimension:
        return "embedding_dimension_mismatch"
    return None


def _embed_for_hybrid(
    embedder: BatchEmbedder, semantic_base: str, hybrid: HybridConfig, *, timeout_s: float,
) -> list[float]:
    prefixed = (
        f"{hybrid.text_prefix}{semantic_base}" if semantic_base else hybrid.text_prefix.strip()
    )
    embed_one = getattr(embedder, "embed_one", None)
    if callable(embed_one):
        raw_vector = embed_one(prefixed, timeout_s=timeout_s)
    else:
        vectors = embedder.embed_many([prefixed])
        if (
            not isinstance(vectors, Sequence)
            or isinstance(vectors, str | bytes | bytearray)
            or len(vectors) != 1
        ):
            raise ValueError("embedding_count_mismatch")
        raw_vector = vectors[0]
    if (
        not isinstance(raw_vector, Sequence)
        or isinstance(raw_vector, str | bytes | bytearray)
        or len(raw_vector) != hybrid.embedding_dimension
    ):
        raise ValueError("invalid_embedding_vector")
    vector: list[float] = []
    for value in raw_vector:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError("invalid_embedding_vector")
        try:
            scalar = float(value)
        except OverflowError as exc:
            raise ValueError("invalid_embedding_vector") from exc
        if not math.isfinite(scalar):
            raise ValueError("invalid_embedding_vector")
        vector.append(scalar)
    # math.hypot tránh tràn/mất chính xác giả với vector nhỏ hoặc lớn, đồng thời bắt vector 0.
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or norm <= 0.0:
        raise ValueError("invalid_embedding_vector")
    return vector


def _blend_and_scale(
    p_tfidf: Any,
    tfidf_classes: Any,
    p_e5_raw: Any,
    e5_classes: Any,
    hybrid: HybridConfig,
) -> Any:
    import numpy as np

    p1 = np.asarray(p_tfidf, dtype=np.float64)
    p2_raw = np.asarray(p_e5_raw, dtype=np.float64)
    # Căn chỉnh thứ tự lớp theo p_tfidf để an toàn ngay cả khi 2 model có thứ tự classes_ khác.
    e5_index = {str(label): idx for idx, label in enumerate(e5_classes)}
    p2 = np.asarray([p2_raw[e5_index[str(label)]] for label in tfidf_classes], dtype=np.float64)

    w = hybrid.tfidf_weight
    if hybrid.blend_method == "logpool":
        logits = (
            w * np.log(np.clip(p1, 1e-12, 1.0)) + (1.0 - w) * np.log(np.clip(p2, 1e-12, 1.0))
        ) / hybrid.temperature
    else:
        combined = w * p1 + (1.0 - w) * p2
        logits = np.log(np.clip(combined, 1e-12, 1.0)) / hybrid.temperature

    logits = logits - float(logits.max())
    exps = np.exp(logits)
    return exps / float(exps.sum())


def _check_environment(environment: Mapping[str, str]) -> None:
    running_python = [str(part) for part in sys.version_info[:2]]
    if environment["python"].split(".")[:2] != running_python:
        raise _NotReady("environment_mismatch")
    for package, key in _PACKAGES:
        try:
            installed = version(package)
        except PackageNotFoundError as exc:
            raise _NotReady("environment_mismatch") from exc
        if installed != environment[key]:
            raise _NotReady("environment_mismatch")


def _check_model(model: Any) -> None:
    if not callable(getattr(model, "predict_proba", None)) or not hasattr(model, "classes_"):
        raise _NotReady("model_interface_invalid")
    if not {str(label) for label in model.classes_} <= _TAXONOMY:
        raise _NotReady("model_label_invalid")
